/*
 * Host-side checks for the hardware-independent IMU firmware modules.
 * Built and run by test_stm32_imu.py; prints one encoded frame as hex on the
 * last line so the Python decoder can be checked against the C encoder.
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

#include "imu_packet.h"
#include "mahony.h"

#define G 9.80665f
#define DT 0.005f

static int failures;

static void check(int ok, const char *what)
{
    if (!ok) {
        fprintf(stderr, "FAIL: %s\n", what);
        ++failures;
    }
}

/* Gravity direction in the sensor frame implied by the quaternion. */
static void predicted_gravity(const mahony_t *f, float v[3])
{
    v[0] = 2.0f * (f->qx * f->qz - f->qw * f->qy);
    v[1] = 2.0f * (f->qw * f->qx + f->qy * f->qz);
    v[2] = f->qw * f->qw - f->qx * f->qx - f->qy * f->qy + f->qz * f->qz;
}

static void test_level_and_still(void)
{
    mahony_t f;
    mahony_init(&f, 0.5f, 0.0f, 0.15f);
    for (int i = 0; i < 2000; ++i) {
        mahony_update(&f, 0, 0, 0, 0, 0, G, DT);
    }
    check(fabsf(f.qw - 1.0f) < 1e-4f, "level and still stays at identity");
}

static void test_initial_tilt_from_gravity(void)
{
    const float angles[][2] = {{0.4f, 0.0f}, {0.0f, -0.6f}, {-0.7f, 0.3f}, {1.2f, -0.2f}};
    for (size_t k = 0; k < sizeof angles / sizeof angles[0]; ++k) {
        float roll = angles[k][0], pitch = angles[k][1];
        float a[3] = {-sinf(pitch) * G, sinf(roll) * cosf(pitch) * G, cosf(roll) * cosf(pitch) * G};
        mahony_t f;
        mahony_init(&f, 0.5f, 0.0f, 0.15f);
        mahony_update(&f, 0, 0, 0, a[0], a[1], a[2], DT);
        float v[3];
        predicted_gravity(&f, v);
        float err = fabsf(v[0] - a[0] / G) + fabsf(v[1] - a[1] / G) + fabsf(v[2] - a[2] / G);
        check(f.initialised && err < 1e-4f, "first accel sample sets roll and pitch");
    }
}

static void test_converges_after_tilt(void)
{
    mahony_t f;
    mahony_init(&f, 0.5f, 0.0f, 0.15f);
    mahony_update(&f, 0, 0, 0, 0, 0, G, DT); /* initialise level */
    float roll = 0.5f;                       /* board is now tilted, gyro missed it */
    float a[3] = {0.0f, sinf(roll) * G, cosf(roll) * G};
    for (int i = 0; i < 4000; ++i) {        /* 20 s */
        mahony_update(&f, 0, 0, 0, a[0], a[1], a[2], DT);
    }
    float v[3];
    predicted_gravity(&f, v);
    check(fabsf(v[1] - sinf(roll)) < 1e-3f && fabsf(v[2] - cosf(roll)) < 1e-3f,
          "accel correction converges to the true tilt");
}

static void test_yaw_integrates_gyro(void)
{
    mahony_t f;
    mahony_init(&f, 0.5f, 0.0f, 0.15f);
    mahony_update(&f, 0, 0, 0, 0, 0, G, DT);
    float rate = 1.0f; /* rad/s about +Z for 1 s */
    for (int i = 0; i < 200; ++i) {
        mahony_update(&f, 0, 0, rate, 0, 0, G, DT);
    }
    float yaw = 2.0f * atan2f(f.qz, f.qw);
    check(fabsf(yaw - 1.0f) < 1e-3f, "gyro z rotation integrates to yaw");
}

static void test_accel_gate(void)
{
    mahony_t f;
    mahony_init(&f, 0.5f, 0.0f, 0.15f);
    mahony_update(&f, 0, 0, 0, 0, 0, G, DT);
    for (int i = 0; i < 400; ++i) { /* strong sideways acceleration, 1.5 g total */
        mahony_update(&f, 0, 0, 0, 1.118f * G, 0, G, DT);
    }
    check(fabsf(f.qw - 1.0f) < 1e-6f, "non-gravity acceleration is rejected by the gate");

    mahony_t g;
    mahony_init(&g, 0.5f, 0.0f, 0.15f);
    mahony_update(&g, 0, 0, 0, 0, 0, 2.0f * G, DT);
    check(!g.initialised, "attitude is not initialised from a non-gravity reading");
}

static void test_crc_vector(void)
{
    const uint8_t text[] = "123456789";
    check(imu_packet_crc16(text, 9) == 0x29B1u, "CRC-16/CCITT-FALSE check value");
}

int main(void)
{
    test_level_and_still();
    test_initial_tilt_from_gravity();
    test_converges_after_tilt();
    test_yaw_integrates_gyro();
    test_accel_gate();
    test_crc_vector();

    imu_sample_t s = {
        .ax = 0.125f, .ay = -9.5f, .az = 1.75f,
        .gx = 0.01f, .gy = -0.02f, .gz = 3.0f,
        .qx = 0.1f, .qy = -0.2f, .qz = 0.3f, .qw = 0.9273618f,
        .timestamp = 0x0123456789ABCDEFull,
    };
    uint8_t frame[IMU_PACKET_LEN];
    uint8_t small[IMU_PACKET_LEN - 1];
    check(imu_packet_encode(&s, IMU_ID_KINECT, 0xBEEF, small, sizeof small) == 0,
          "encoder rejects small buffer");
    size_t n = imu_packet_encode(&s, IMU_ID_KINECT, 0xBEEF, frame, sizeof frame);
    check(n == IMU_PACKET_LEN && n == 58, "frame length is 58 bytes");

    for (size_t i = 0; i < n; ++i) {
        printf("%02x", frame[i]);
    }
    printf("\n");
    return failures ? EXIT_FAILURE : EXIT_SUCCESS;
}
