/*
 * One measured IMU sample as produced by the STM32 IMU module.
 *
 * Units:
 *   ax, ay, az  m/s^2   accelerometer, MPU-6050 sensor axes, gravity included
 *   gx, gy, gz  rad/s   gyroscope, MPU-6050 sensor axes, startup bias removed
 *   qx..qw      -       Mahony unit quaternion: sensor frame relative to a
 *                       gravity-aligned frame (yaw is relative, it drifts:
 *                       there is no magnetometer)
 *   timestamp   us      STM32 microsecond clock since boot, taken when the
 *                       sample was read from the sensor
 */
#ifndef IMU_SAMPLE_H
#define IMU_SAMPLE_H

#include <stdint.h>

typedef struct {
    float ax;
    float ay;
    float az;
    float gx;
    float gy;
    float gz;
    float qx;
    float qy;
    float qz;
    float qw;
    uint64_t timestamp;
} imu_sample_t;

#endif /* IMU_SAMPLE_H */
