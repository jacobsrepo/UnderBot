/*
 * Six-axis Mahony attitude filter (accelerometer + gyroscope).
 *
 * The quaternion rotates vectors from the sensor frame into a gravity-aligned
 * reference frame whose +Z points up. Roll and pitch are corrected by gravity;
 * yaw is only integrated from the gyroscope and therefore drifts.
 *
 * Hardware-independent so it can be unit tested on a host computer.
 */
#ifndef MAHONY_H
#define MAHONY_H

#include <stdbool.h>

typedef struct {
    float qw, qx, qy, qz;   /* unit quaternion, scalar first internally */
    float two_kp;           /* 2 * proportional gain */
    float two_ki;           /* 2 * integral gain */
    float integral_x, integral_y, integral_z; /* integral feedback, rad/s */
    float accel_gate;       /* reject accel when | |a|/g - 1 | > gate; 0 = off */
    bool initialised;       /* false until the first accel sample sets attitude */
} mahony_t;

/* kp, ki: filter gains (typical kp = 0.5, ki = 0.0 to 0.05).
 * accel_gate: fraction of 1 g, e.g. 0.15 ignores accel outside 0.85 g..1.15 g. */
void mahony_init(mahony_t *filter, float kp, float ki, float accel_gate);

/* Forget the attitude; the next update re-initialises it from gravity. */
void mahony_reset(mahony_t *filter);

/* gx, gy, gz in rad/s; ax, ay, az in any consistent unit (m/s^2 here);
 * dt in seconds, must be > 0. */
void mahony_update(mahony_t *filter,
                   float gx, float gy, float gz,
                   float ax, float ay, float az,
                   float dt);

#endif /* MAHONY_H */
