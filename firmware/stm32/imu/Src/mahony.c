#include "mahony.h"

#include <math.h>

#define MAHONY_STANDARD_GRAVITY 9.80665f

static void normalise_quaternion(mahony_t *f)
{
    float norm = sqrtf(f->qw * f->qw + f->qx * f->qx + f->qy * f->qy + f->qz * f->qz);
    if (norm > 0.0f) {
        float inv = 1.0f / norm;
        f->qw *= inv;
        f->qx *= inv;
        f->qy *= inv;
        f->qz *= inv;
    } else {
        f->qw = 1.0f;
        f->qx = f->qy = f->qz = 0.0f;
    }
}

/* Roll and pitch from gravity, yaw = 0, so the filter does not have to
 * converge from identity after power-up. */
static void initialise_from_accel(mahony_t *f, float ax, float ay, float az)
{
    float roll = atan2f(ay, az);
    float pitch = atan2f(-ax, sqrtf(ay * ay + az * az));
    float cr = cosf(0.5f * roll), sr = sinf(0.5f * roll);
    float cp = cosf(0.5f * pitch), sp = sinf(0.5f * pitch);

    /* ZYX Euler (yaw = 0) to quaternion. */
    f->qw = cr * cp;
    f->qx = sr * cp;
    f->qy = cr * sp;
    f->qz = -sr * sp;
    normalise_quaternion(f);
    f->initialised = true;
}

void mahony_init(mahony_t *filter, float kp, float ki, float accel_gate)
{
    filter->two_kp = 2.0f * kp;
    filter->two_ki = 2.0f * ki;
    filter->accel_gate = accel_gate;
    mahony_reset(filter);
}

void mahony_reset(mahony_t *filter)
{
    filter->qw = 1.0f;
    filter->qx = filter->qy = filter->qz = 0.0f;
    filter->integral_x = filter->integral_y = filter->integral_z = 0.0f;
    filter->initialised = false;
}

void mahony_update(mahony_t *f,
                   float gx, float gy, float gz,
                   float ax, float ay, float az,
                   float dt)
{
    if (!(dt > 0.0f)) {
        return;
    }

    float accel_norm = sqrtf(ax * ax + ay * ay + az * az);
    bool use_accel = accel_norm > 0.0f;
    if (use_accel && f->accel_gate > 0.0f) {
        float ratio = accel_norm / MAHONY_STANDARD_GRAVITY;
        use_accel = fabsf(ratio - 1.0f) <= f->accel_gate;
    }

    if (!f->initialised) {
        if (!use_accel) {
            return; /* wait for a trustworthy gravity reading */
        }
        initialise_from_accel(f, ax, ay, az);
        return;
    }

    if (use_accel) {
        float inv = 1.0f / accel_norm;
        ax *= inv;
        ay *= inv;
        az *= inv;

        /* Half of the gravity direction predicted by the current attitude,
         * expressed in the sensor frame. */
        float half_vx = f->qx * f->qz - f->qw * f->qy;
        float half_vy = f->qw * f->qx + f->qy * f->qz;
        float half_vz = f->qw * f->qw - 0.5f + f->qz * f->qz;

        /* Error: cross product of measured and predicted gravity. */
        float half_ex = ay * half_vz - az * half_vy;
        float half_ey = az * half_vx - ax * half_vz;
        float half_ez = ax * half_vy - ay * half_vx;

        if (f->two_ki > 0.0f) {
            f->integral_x += f->two_ki * half_ex * dt;
            f->integral_y += f->two_ki * half_ey * dt;
            f->integral_z += f->two_ki * half_ez * dt;
            gx += f->integral_x;
            gy += f->integral_y;
            gz += f->integral_z;
        } else {
            f->integral_x = f->integral_y = f->integral_z = 0.0f;
        }

        gx += f->two_kp * half_ex;
        gy += f->two_kp * half_ey;
        gz += f->two_kp * half_ez;
    }

    /* Integrate q_dot = 0.5 * q (x) (0, w). */
    gx *= 0.5f * dt;
    gy *= 0.5f * dt;
    gz *= 0.5f * dt;
    float qw = f->qw, qx = f->qx, qy = f->qy, qz = f->qz;
    f->qw += -qx * gx - qy * gy - qz * gz;
    f->qx += qw * gx + qy * gz - qz * gy;
    f->qy += qw * gy - qx * gz + qz * gx;
    f->qz += qw * gz + qx * gy - qy * gx;
    normalise_quaternion(f);
}
