#include "imu_packet.h"

#include <string.h>

uint16_t imu_packet_crc16(const uint8_t *data, size_t length)
{
    uint16_t crc = 0xFFFFu;
    for (size_t i = 0; i < length; ++i) {
        crc ^= (uint16_t)((uint16_t)data[i] << 8);
        for (int bit = 0; bit < 8; ++bit) {
            crc = (crc & 0x8000u) ? (uint16_t)((crc << 1) ^ 0x1021u) : (uint16_t)(crc << 1);
        }
    }
    return crc;
}

static uint8_t *put_u16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
    return p + 2;
}

static uint8_t *put_u32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
    return p + 4;
}

static uint8_t *put_u64(uint8_t *p, uint64_t v)
{
    p = put_u32(p, (uint32_t)v);
    return put_u32(p, (uint32_t)(v >> 32));
}

static uint8_t *put_f32(uint8_t *p, float v)
{
    uint32_t bits;
    memcpy(&bits, &v, sizeof bits);
    return put_u32(p, bits);
}

size_t imu_packet_encode(const imu_sample_t *s, uint8_t imu_id, uint16_t seq,
                         uint8_t *buffer, size_t capacity)
{
    if (capacity < IMU_PACKET_LEN) {
        return 0;
    }

    uint8_t *p = buffer;
    *p++ = IMU_PACKET_SYNC0;
    *p++ = IMU_PACKET_SYNC1;
    *p++ = IMU_PACKET_VERSION;
    *p++ = IMU_PACKET_TYPE_IMU;
    *p++ = IMU_PACKET_PAYLOAD_LEN;
    p = put_u16(p, seq);

    *p++ = imu_id;
    p = put_u64(p, s->timestamp);
    p = put_f32(p, s->ax);
    p = put_f32(p, s->ay);
    p = put_f32(p, s->az);
    p = put_f32(p, s->gx);
    p = put_f32(p, s->gy);
    p = put_f32(p, s->gz);
    p = put_f32(p, s->qx);
    p = put_f32(p, s->qy);
    p = put_f32(p, s->qz);
    p = put_f32(p, s->qw);

    uint16_t crc = imu_packet_crc16(buffer + 2, (size_t)(p - (buffer + 2)));
    p = put_u16(p, crc);
    return (size_t)(p - buffer);
}
