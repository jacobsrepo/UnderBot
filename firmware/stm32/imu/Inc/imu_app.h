/*
 * IMU collection loop for up to IMU_APP_MAX_SENSORS MPU-6050s:
 * read -> unit conversion -> per-IMU Mahony filter -> imu_sample_t ->
 * framed UART transmission (DMA) to the Pi bridge node.
 *
 * The index of a sensor in imu_app_config_t.sensors is its imu_id on the wire
 * (IMU_ID_BODY = 0, IMU_ID_KINECT = 1, see imu_packet.h).
 *
 * Call imu_app_init() once after the CubeMX peripheral init, with the robot
 * held still (gyro bias of every IMU is measured during init), then call
 * imu_app_poll() continuously from the main loop.
 */
#ifndef IMU_APP_H
#define IMU_APP_H

#include <stdbool.h>
#include <stdint.h>

#include "imu_packet.h"
#include "imu_sample.h"
#include "mpu6050.h"
#include "stm32f4xx_hal.h"

#define IMU_APP_MAX_SENSORS 2u

typedef struct {
    I2C_HandleTypeDef *hi2c;     /* I2C bus of this MPU-6050 */
    uint8_t addr7;               /* MPU6050_ADDR_AD0_LOW (0x68) or _HIGH (0x69) */
} imu_app_sensor_config_t;

typedef struct {
    imu_app_sensor_config_t sensors[IMU_APP_MAX_SENSORS];
    uint8_t sensor_count;        /* 1..IMU_APP_MAX_SENSORS */
    UART_HandleTypeDef *huart;   /* link to the Pi; TX DMA must be configured */
    TIM_HandleTypeDef *htim_us;  /* free-running 32-bit timer: TIM2 or TIM5 */
} imu_app_config_t;

typedef struct {
    bool online;                 /* init and calibration succeeded */
    uint32_t samples;            /* samples produced (seq counter, unwrapped) */
    uint32_t tx_dropped;         /* samples replaced before the UART could send them */
    uint32_t i2c_errors;         /* failed sensor transactions */
    uint32_t sensor_reinits;     /* sensor resets after repeated errors */
} imu_app_stats_t;

/* Initialises every configured IMU. Returns HAL_OK only if all of them work;
 * otherwise the first error, while IMUs that did initialise keep running. */
HAL_StatusTypeDef imu_app_init(const imu_app_config_t *config);
void imu_app_poll(void);

/* Latest sample and counters of one IMU (NULL for an unknown imu_id). */
const imu_sample_t *imu_app_latest(uint8_t imu_id);
const imu_app_stats_t *imu_app_stats(uint8_t imu_id);

#endif /* IMU_APP_H */
