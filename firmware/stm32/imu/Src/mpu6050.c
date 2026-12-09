#include "mpu6050.h"

#define REG_SMPLRT_DIV    0x19u
#define REG_CONFIG        0x1Au
#define REG_GYRO_CONFIG   0x1Bu
#define REG_ACCEL_CONFIG  0x1Cu
#define REG_INT_PIN_CFG   0x37u
#define REG_INT_ENABLE    0x38u
#define REG_INT_STATUS    0x3Au   /* followed by ACCEL_XOUT_H..GYRO_ZOUT_L */
#define REG_PWR_MGMT_1    0x6Bu
#define REG_WHO_AM_I      0x75u

#define WHO_AM_I_MPU6050  0x68u
#define I2C_TIMEOUT_MS    5u

#define ACCEL_LSB_PER_G     8192.0f   /* +/-4 g */
#define GYRO_LSB_PER_DPS    65.5f     /* +/-500 deg/s */
#define STANDARD_GRAVITY    9.80665f
#define DEG_TO_RAD          0.017453292519943295f

/* A still sensor's gyro noise is ~0.005 rad/s RMS at this bandwidth; a peak to
 * peak spread above this means the board moved during calibration. */
#define CALIBRATION_MAX_SPREAD_RAD_S 0.1f
#define CALIBRATION_TIMEOUT_MS       5000u

static HAL_StatusTypeDef write_reg(mpu6050_t *dev, uint8_t reg, uint8_t value)
{
    return HAL_I2C_Mem_Write(dev->hi2c, dev->addr8, reg, I2C_MEMADD_SIZE_8BIT,
                             &value, 1, I2C_TIMEOUT_MS);
}

static int16_t be16(const uint8_t *p)
{
    return (int16_t)(((uint16_t)p[0] << 8) | p[1]);
}

HAL_StatusTypeDef mpu6050_init(mpu6050_t *dev, I2C_HandleTypeDef *hi2c, uint8_t addr7)
{
    dev->hi2c = hi2c;
    dev->addr8 = (uint16_t)(addr7 << 1);

    uint8_t who = 0;
    HAL_StatusTypeDef st = HAL_I2C_Mem_Read(hi2c, dev->addr8, REG_WHO_AM_I,
                                            I2C_MEMADD_SIZE_8BIT, &who, 1, I2C_TIMEOUT_MS);
    if (st != HAL_OK) {
        return st;
    }
    if (who != WHO_AM_I_MPU6050) {
        return HAL_ERROR; /* not an MPU-6050 (clones such as MPU-6500 report 0x70) */
    }

    if ((st = write_reg(dev, REG_PWR_MGMT_1, 0x80u)) != HAL_OK) { /* device reset */
        return st;
    }
    HAL_Delay(100);

    const uint8_t config[][2] = {
        {REG_PWR_MGMT_1, 0x01u},            /* wake, PLL with X gyro reference */
        {REG_SMPLRT_DIV, MPU6050_SMPLRT_DIV},
        {REG_CONFIG, 0x03u},                /* DLPF 44/42 Hz, gyro rate 1 kHz */
        {REG_GYRO_CONFIG, 0x08u},           /* FS_SEL = 1: +/-500 deg/s */
        {REG_ACCEL_CONFIG, 0x08u},          /* AFS_SEL = 1: +/-4 g */
        {REG_INT_PIN_CFG, 0x00u},           /* status cleared by reading INT_STATUS */
        {REG_INT_ENABLE, 0x01u},            /* DATA_RDY_EN */
    };
    for (size_t i = 0; i < sizeof config / sizeof config[0]; ++i) {
        if ((st = write_reg(dev, config[i][0], config[i][1])) != HAL_OK) {
            return st;
        }
    }
    HAL_Delay(50); /* let the PLL and DLPF settle */
    return HAL_OK;
}

HAL_StatusTypeDef mpu6050_read(mpu6050_t *dev, mpu6050_reading_t *out, bool *ready)
{
    uint8_t buf[15]; /* INT_STATUS, accel x/y/z, temperature, gyro x/y/z */
    *ready = false;

    HAL_StatusTypeDef st = HAL_I2C_Mem_Read(dev->hi2c, dev->addr8, REG_INT_STATUS,
                                            I2C_MEMADD_SIZE_8BIT, buf, sizeof buf,
                                            I2C_TIMEOUT_MS);
    if (st != HAL_OK || (buf[0] & 0x01u) == 0u) {
        return st;
    }

    const float accel_scale = STANDARD_GRAVITY / ACCEL_LSB_PER_G;
    const float gyro_scale = DEG_TO_RAD / GYRO_LSB_PER_DPS;
    for (int i = 0; i < 3; ++i) {
        out->accel[i] = (float)be16(&buf[1 + 2 * i]) * accel_scale;
        out->gyro[i] = (float)be16(&buf[9 + 2 * i]) * gyro_scale - dev->gyro_bias[i];
    }
    out->temperature_c = (float)be16(&buf[7]) / 340.0f + 36.53f;
    *ready = true;
    return HAL_OK;
}

HAL_StatusTypeDef mpu6050_calibrate_gyro(mpu6050_t *dev, uint16_t samples)
{
    if (samples == 0u) {
        return HAL_ERROR;
    }

    float saved[3] = {dev->gyro_bias[0], dev->gyro_bias[1], dev->gyro_bias[2]};
    float sum[3] = {0.0f, 0.0f, 0.0f};
    float lo[3] = {1e9f, 1e9f, 1e9f};
    float hi[3] = {-1e9f, -1e9f, -1e9f};
    dev->gyro_bias[0] = dev->gyro_bias[1] = dev->gyro_bias[2] = 0.0f;

    uint32_t start = HAL_GetTick();
    uint16_t taken = 0;
    while (taken < samples) {
        if (HAL_GetTick() - start > CALIBRATION_TIMEOUT_MS) {
            goto fail;
        }
        mpu6050_reading_t r;
        bool ready;
        if (mpu6050_read(dev, &r, &ready) != HAL_OK) {
            goto fail;
        }
        if (!ready) {
            continue;
        }
        for (int i = 0; i < 3; ++i) {
            sum[i] += r.gyro[i];
            if (r.gyro[i] < lo[i]) lo[i] = r.gyro[i];
            if (r.gyro[i] > hi[i]) hi[i] = r.gyro[i];
        }
        ++taken;
    }

    for (int i = 0; i < 3; ++i) {
        if (hi[i] - lo[i] > CALIBRATION_MAX_SPREAD_RAD_S) {
            goto fail;
        }
    }
    for (int i = 0; i < 3; ++i) {
        dev->gyro_bias[i] = sum[i] / (float)samples;
    }
    return HAL_OK;

fail:
    dev->gyro_bias[0] = saved[0];
    dev->gyro_bias[1] = saved[1];
    dev->gyro_bias[2] = saved[2];
    return HAL_ERROR;
}
