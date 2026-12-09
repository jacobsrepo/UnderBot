/*
 * MPU-6050 accelerometer/gyroscope driver for STM32 HAL (blocking I2C).
 *
 * Configuration applied by mpu6050_init():
 *   clock      PLL with X-gyro reference
 *   DLPF       CONFIG = 3 (accel 44 Hz, gyro 42 Hz bandwidth)
 *   rate       1 kHz / (1 + MPU6050_SMPLRT_DIV) = 200 Hz
 *   gyro       +/-500 deg/s  (65.5 LSB per deg/s)
 *   accel      +/-4 g        (8192 LSB per g)
 *   interrupt  DATA_RDY flag enabled (polled through INT_STATUS)
 */
#ifndef MPU6050_H
#define MPU6050_H

#include <stdbool.h>
#include <stdint.h>

#include "stm32f4xx_hal.h"

#define MPU6050_ADDR_AD0_LOW   0x68u  /* 7-bit address, AD0 pin to GND */
#define MPU6050_ADDR_AD0_HIGH  0x69u  /* 7-bit address, AD0 pin to VCC */
#define MPU6050_SMPLRT_DIV     4u     /* 200 Hz output data rate */
#define MPU6050_SAMPLE_RATE_HZ (1000.0f / (1.0f + (float)MPU6050_SMPLRT_DIV))

typedef struct {
    I2C_HandleTypeDef *hi2c;
    uint16_t addr8;          /* HAL 8-bit (shifted) address */
    float gyro_bias[3];      /* rad/s, subtracted from every reading */
} mpu6050_t;

typedef struct {
    float accel[3];          /* m/s^2, sensor axes */
    float gyro[3];           /* rad/s, sensor axes, bias removed */
    float temperature_c;     /* die temperature, deg C */
} mpu6050_reading_t;

/* Resets and configures the sensor; checks WHO_AM_I. Bias is preserved. */
HAL_StatusTypeDef mpu6050_init(mpu6050_t *dev, I2C_HandleTypeDef *hi2c, uint8_t addr7);

/* Reads INT_STATUS and all measurement registers in one burst. *ready is set
 * only when a new sample was latched since the previous read. */
HAL_StatusTypeDef mpu6050_read(mpu6050_t *dev, mpu6050_reading_t *out, bool *ready);

/* Averages `samples` readings to estimate gyro bias. The sensor must be still.
 * Returns HAL_ERROR (bias unchanged) if motion was detected. */
HAL_StatusTypeDef mpu6050_calibrate_gyro(mpu6050_t *dev, uint16_t samples);

#endif /* MPU6050_H */
