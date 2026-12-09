#include "imu_clock.h"

static TIM_HandleTypeDef *clock_timer;
static uint32_t last_count;
static uint64_t wrap_offset;

HAL_StatusTypeDef imu_clock_init(TIM_HandleTypeDef *htim)
{
    if (htim->Instance != TIM2 && htim->Instance != TIM5) {
        return HAL_ERROR; /* only TIM2 and TIM5 are 32-bit on the STM32F4 */
    }

    /* APB1 timers run at 2 x PCLK1 whenever the APB1 prescaler is not 1. */
    uint32_t timer_clock = HAL_RCC_GetPCLK1Freq();
    if ((RCC->CFGR & RCC_CFGR_PPRE1) != RCC_CFGR_PPRE1_DIV1) {
        timer_clock *= 2u;
    }
    if (timer_clock % 1000000u != 0u) {
        return HAL_ERROR; /* a 1 MHz tick needs an integer prescaler */
    }

    HAL_TIM_Base_Stop(htim);
    __HAL_TIM_SET_PRESCALER(htim, timer_clock / 1000000u - 1u);
    __HAL_TIM_SET_AUTORELOAD(htim, 0xFFFFFFFFu);
    htim->Instance->EGR = TIM_EGR_UG;          /* load the new prescaler now */
    __HAL_TIM_CLEAR_FLAG(htim, TIM_FLAG_UPDATE);
    __HAL_TIM_SET_COUNTER(htim, 0u);

    clock_timer = htim;
    last_count = 0u;
    wrap_offset = 0u;
    return HAL_TIM_Base_Start(htim);
}

uint64_t imu_clock_now_us(void)
{
    uint32_t primask = __get_PRIMASK();
    __disable_irq();
    uint32_t now = clock_timer->Instance->CNT;
    if (now < last_count) {
        wrap_offset += 1ull << 32;
    }
    last_count = now;
    uint64_t result = wrap_offset | now;
    __set_PRIMASK(primask);
    return result;
}
