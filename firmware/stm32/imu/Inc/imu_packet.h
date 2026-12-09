/*
 * STM32 -> Raspberry Pi serial frame, version 1.
 *
 * All multi-byte fields are little-endian; floats are IEEE-754 binary32.
 *
 *   offset size field
 *   0      1    sync0      0xAA
 *   1      1    sync1      0x55
 *   2      1    version    IMU_PACKET_VERSION
 *   3      1    msg_type   IMU_PACKET_TYPE_IMU
 *   4      1    length     payload length in bytes (49 for IMU)
 *   5      2    seq        uint16, wraps; for IMU frames it counts per imu_id,
 *                          so a gap means a sample of that IMU was dropped
 *   7      49   payload    see below
 *   56     2    crc        CRC-16/CCITT-FALSE over bytes 2..55
 *
 * IMU payload (msg_type 0x01):
 *   0  uint8  imu_id     which IMU (IMU_ID_BODY, IMU_ID_KINECT, ...)
 *   1  uint64 timestamp  us
 *   9  float  ax         m/s^2
 *   13 float  ay         m/s^2
 *   17 float  az         m/s^2
 *   21 float  gx         rad/s
 *   25 float  gy         rad/s
 *   29 float  gz         rad/s
 *   33 float  qx
 *   37 float  qy
 *   41 float  qz
 *   45 float  qw
 *
 * Other STM32 data sent to the same bridge must use a new msg_type with the
 * same header and CRC so one parser can demultiplex the stream.
 */
#ifndef IMU_PACKET_H
#define IMU_PACKET_H

#include <stddef.h>
#include <stdint.h>

#include "imu_sample.h"

#define IMU_PACKET_SYNC0        0xAAu
#define IMU_PACKET_SYNC1        0x55u
#define IMU_PACKET_VERSION      1u
#define IMU_PACKET_TYPE_IMU     0x01u
#define IMU_PACKET_HEADER_LEN   7u
#define IMU_PACKET_PAYLOAD_LEN  49u
#define IMU_PACKET_CRC_LEN      2u
#define IMU_PACKET_LEN (IMU_PACKET_HEADER_LEN + IMU_PACKET_PAYLOAD_LEN + IMU_PACKET_CRC_LEN)

/* imu_id values. Keep in step with IMU_NAMES in tools/stm32_frames.py. */
#define IMU_ID_BODY    0u   /* MPU-6050 on the robot body, next to the STM32 */
#define IMU_ID_KINECT  1u   /* MPU-6050 mounted on top of the Kinect camera */

/* CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflection, no xorout. */
uint16_t imu_packet_crc16(const uint8_t *data, size_t length);

/* Writes one frame into buffer. Returns IMU_PACKET_LEN, or 0 if capacity is
 * too small. */
size_t imu_packet_encode(const imu_sample_t *sample, uint8_t imu_id, uint16_t seq,
                         uint8_t *buffer, size_t capacity);

#endif /* IMU_PACKET_H */
