/*
 * 64-bit microsecond clock built on a free-running 32-bit timer (TIM2 or TIM5
 * on the STM32F446). The hardware counter wraps every ~71.6 minutes; the
 * software extension is correct as long as imu_clock_now_us() is called at
 * least once per wrap, which the 200 Hz IMU loop guarantees.
 */
#ifndef IMU_CLOCK_H
#define IMU_CLOCK_H

#include <stdint.h>

#include "stm32f4xx_hal.h"

/* Reprograms the timer prescaler for 1 MHz from the actual APB1 timer clock,
 * sets a 32-bit auto-reload, and starts it. */
HAL_StatusTypeDef imu_clock_init(TIM_HandleTypeDef *htim);

/* Microseconds since imu_clock_init(). Safe to call from interrupts. */
uint64_t imu_clock_now_us(void);

#endif /* IMU_CLOCK_H */
