#include "imu_app.h"

#include <string.h>

#include "imu_clock.h"
#include "mahony.h"

#define IMU_MAHONY_KP           0.5f
#define IMU_MAHONY_KI           0.0f
#define IMU_MAHONY_ACCEL_GATE   0.15f   /* trust accel only within 0.85..1.15 g */
#define IMU_CALIBRATION_SAMPLES 400u    /* 2 s at 200 Hz */
#define IMU_CALIBRATION_TRIES   3
#define IMU_MAX_DT_S            0.05f   /* longer gaps use the nominal period */
#define IMU_REINIT_AFTER_ERRORS 10u
/* Skip I2C polling until 80 % of a sample period has passed since the last one. */
#define IMU_POLL_HOLDOFF_US     ((uint64_t)(0.8f * 1e6f / MPU6050_SAMPLE_RATE_HZ))

typedef struct {
    imu_app_sensor_config_t cfg;
    mpu6050_t sensor;
    mahony_t filter;
    imu_sample_t latest;
    imu_app_stats_t stats;
    uint64_t previous_timestamp;
    bool have_previous;
    uint32_t consecutive_errors;
    bool frame_pending;                 /* frame waits for the UART */
    uint8_t frame[IMU_PACKET_LEN];
} imu_channel_t;

static imu_channel_t channels[IMU_APP_MAX_SENSORS];
static uint8_t channel_count;
static UART_HandleTypeDef *uart;
static uint8_t next_to_send;            /* round-robin start for fairness */
static uint8_t tx_buffer[IMU_PACKET_LEN]; /* owned by DMA while a transfer runs */

static void restart_sensor(imu_channel_t *ch)
{
    ++ch->stats.sensor_reinits;
    ch->consecutive_errors = 0;
    ch->have_previous = false;
    mahony_reset(&ch->filter);
    (void)mpu6050_init(&ch->sensor, ch->cfg.hi2c, ch->cfg.addr7); /* keeps gyro bias */
}

static HAL_StatusTypeDef start_channel(imu_channel_t *ch)
{
    HAL_StatusTypeDef st = mpu6050_init(&ch->sensor, ch->cfg.hi2c, ch->cfg.addr7);
    if (st != HAL_OK) {
        return st;
    }
    for (int attempt = 0; attempt < IMU_CALIBRATION_TRIES; ++attempt) {
        if ((st = mpu6050_calibrate_gyro(&ch->sensor, IMU_CALIBRATION_SAMPLES)) == HAL_OK) {
            ch->stats.online = true;
            return HAL_OK;
        }
    }
    return st; /* the robot kept moving, or the sensor stopped responding */
}

HAL_StatusTypeDef imu_app_init(const imu_app_config_t *config)
{
    if (config->sensor_count == 0u || config->sensor_count > IMU_APP_MAX_SENSORS) {
        return HAL_ERROR;
    }
    memset(channels, 0, sizeof channels);
    channel_count = config->sensor_count;
    uart = config->huart;
    next_to_send = 0;

    HAL_StatusTypeDef result = imu_clock_init(config->htim_us);
    if (result != HAL_OK) {
        return result;
    }
    for (uint8_t id = 0; id < channel_count; ++id) {
        imu_channel_t *ch = &channels[id];
        ch->cfg = config->sensors[id];
        mahony_init(&ch->filter, IMU_MAHONY_KP, IMU_MAHONY_KI, IMU_MAHONY_ACCEL_GATE);
        HAL_StatusTypeDef st = start_channel(ch);
        if (st != HAL_OK && result == HAL_OK) {
            result = st;
        }
    }
    return result;
}

static void poll_channel(uint8_t id, imu_channel_t *ch)
{
    uint64_t now_us = imu_clock_now_us();
    if (ch->have_previous && now_us - ch->previous_timestamp < IMU_POLL_HOLDOFF_US) {
        return; /* next sample is not due yet; leave the bus and CPU free */
    }
    mpu6050_reading_t r;
    bool ready;

    if (mpu6050_read(&ch->sensor, &r, &ready) != HAL_OK) {
        ++ch->stats.i2c_errors;
        if (++ch->consecutive_errors >= IMU_REINIT_AFTER_ERRORS) {
            restart_sensor(ch);
        }
        return;
    }
    ch->consecutive_errors = 0;
    if (!ready) {
        return;
    }

    float dt = 1.0f / MPU6050_SAMPLE_RATE_HZ;
    if (ch->have_previous) {
        float measured = (float)(now_us - ch->previous_timestamp) * 1e-6f;
        if (measured > 0.0f && measured <= IMU_MAX_DT_S) {
            dt = measured;
        }
    }
    ch->previous_timestamp = now_us;
    ch->have_previous = true;

    mahony_t *f = &ch->filter;
    mahony_update(f, r.gyro[0], r.gyro[1], r.gyro[2], r.accel[0], r.accel[1], r.accel[2], dt);
    if (!f->initialised) {
        return; /* no trustworthy gravity reading yet: do not publish */
    }

    imu_sample_t *s = &ch->latest;
    s->ax = r.accel[0];
    s->ay = r.accel[1];
    s->az = r.accel[2];
    s->gx = r.gyro[0];
    s->gy = r.gyro[1];
    s->gz = r.gyro[2];
    s->qx = f->qx;
    s->qy = f->qy;
    s->qz = f->qz;
    s->qw = f->qw;
    s->timestamp = now_us;

    if (ch->frame_pending) {
        ++ch->stats.tx_dropped; /* older frame never got the UART; newest wins */
    }
    (void)imu_packet_encode(s, id, (uint16_t)ch->stats.samples++, ch->frame, sizeof ch->frame);
    ch->frame_pending = true;
}

/* Start sending the next waiting frame if the UART is idle. */
static void flush_frames(void)
{
    if (uart->gState != HAL_UART_STATE_READY) {
        return;
    }
    for (uint8_t i = 0; i < channel_count; ++i) {
        uint8_t id = (uint8_t)((next_to_send + i) % channel_count);
        imu_channel_t *ch = &channels[id];
        if (!ch->frame_pending) {
            continue;
        }
        memcpy(tx_buffer, ch->frame, sizeof tx_buffer);
        ch->frame_pending = false;
        next_to_send = (uint8_t)((id + 1u) % channel_count);
        if (HAL_UART_Transmit_DMA(uart, tx_buffer, sizeof tx_buffer) != HAL_OK) {
            ++ch->stats.tx_dropped;
        }
        return;
    }
}

void imu_app_poll(void)
{
    for (uint8_t id = 0; id < channel_count; ++id) {
        if (channels[id].stats.online) {
            poll_channel(id, &channels[id]);
        }
        flush_frames(); /* send as soon as possible, between sensor reads */
    }
}

const imu_sample_t *imu_app_latest(uint8_t imu_id)
{
    return imu_id < channel_count ? &channels[imu_id].latest : NULL;
}

const imu_app_stats_t *imu_app_stats(uint8_t imu_id)
{
    return imu_id < channel_count ? &channels[imu_id].stats : NULL;
}
