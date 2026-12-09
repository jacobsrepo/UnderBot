# STM32 firmware

Low-level firmware for the UnderBot STM32 controller. The first module collects
IMU data from two MPU-6050s and streams it to the Raspberry Pi, where a future
STM32 bridge ROS node will combine it with the other STM32 data.

| `imu_id` | Name | Mounted |
| --- | --- | --- |
| 0 (`IMU_ID_BODY`) | body | on the robot body, next to the STM32 |
| 1 (`IMU_ID_KINECT`) | kinect | on top of the Kinect depth camera |

Status: written and checked on a host computer (see [Validation](#validation)).
It has **not yet been flashed or measured on hardware.**

| Item | Selection |
| --- | --- |
| Board | ST Nucleo-F446RE (STM32F446RE, 180 MHz, FPU) |
| IMUs | 2 × MPU-6050 (GY-521 breakout), I2C |
| Toolchain | STM32CubeIDE, C, STM32 HAL |
| Attitude filter | 6-axis Mahony (accelerometer + gyroscope) |
| Output | 200 Hz per IMU, binary frames over UART to the Pi |

## Data collected

Each IMU produces its own stream of samples, each sample an `imu_sample_t`
from [imu/Inc/imu_sample.h](imu/Inc/imu_sample.h). Every frame on the wire also
carries the `imu_id` it came from. Each IMU has its own Mahony filter and gyro
bias.

| Variable | Type | Unit | Source |
| --- | --- | --- | --- |
| `ax`, `ay`, `az` | float | m/s² | Accelerometer, ±4 g range, gravity included |
| `gx`, `gy`, `gz` | float | rad/s | Gyroscope, ±500 °/s range, startup bias removed |
| `qx`, `qy`, `qz`, `qw` | float | — | Mahony filter (unit quaternion) |
| `timestamp` | uint64 | µs | STM32 clock (TIM2, 1 MHz) |

All axes are the chip axes printed on each breakout. The quaternion
rotates sensor-frame vectors into a gravity-aligned frame (+Z up). Roll and pitch
are corrected by gravity; **yaw is gyro-only and drifts** because the MPU-6050
has no magnetometer, and the two IMUs' yaw references are independent. Mapping
each sensor's mounting to its frame (body IMU → `base_link`, Kinect IMU → the
camera link) belongs to the TF tree/bridge, not to the firmware.

`timestamp` is the STM32 time at which the sample was read. It can be up to one
sample period (5 ms) after the sensor latched it.

## Module layout

```text
imu/Inc, imu/Src
  imu_sample.h            the collected fields
  mpu6050.[ch]            I2C driver: init, burst read, gyro-bias calibration   (HAL)
  mahony.[ch]             6-axis Mahony filter                                  (portable)
  imu_clock.[ch]          64-bit microsecond clock on 32-bit TIM2                (HAL)
  imu_packet.[ch]         serial frame encoder + CRC                             (portable)
  imu_app.[ch]            read -> convert -> filter -> sample -> UART DMA        (HAL)
tools/stm32_frames.py     reference Python decoder for the Pi bridge node
tests/                    host tests (C filter/encoder + Python decoder)
```

## Wiring (Nucleo-F446RE)

Both IMUs share I2C1 and are told apart by their address:

| GY-521 pin | Body IMU (id 0) | Kinect IMU (id 1) | Notes |
| --- | --- | --- | --- |
| VCC | 3V3 (or 5V) | 3V3 (or 5V) | GY-521 has its own 3.3 V regulator |
| GND | GND | GND | |
| SCL | PB8 (Arduino D15) | PB8 (same bus) | I2C1_SCL |
| SDA | PB9 (Arduino D14) | PB9 (same bus) | I2C1_SDA |
| AD0 | GND → 0x68 | **3V3 → 0x69** | the only wiring difference |
| INT | not connected | not connected | data-ready is polled through INT_STATUS |

Each GY-521 has its own 4.7 kΩ pull-ups, so two boards give about 2.35 kΩ,
which is fine. The cable up to the Kinect is the weak point:

- **Up to about 50 cm**: same bus at 400 kHz. Use twisted SCL/GND and SDA/GND
  pairs, or a shielded cable.
- **Longer, or I2C errors in `imu_app_stats(IMU_ID_KINECT)`**: drop I2C1 to
  100 kHz. Alternatively, give the Kinect IMU its own bus (I2C3: PA8 = SCL,
  PC9 = SDA; check in the CubeMX pinout) so the body IMU stays at 400 kHz. Then
  change only the `hi2c` of sensor 1 in `main.c`.

Link to the Pi: USART2 (PA2/PA3) is wired to the on-board ST-LINK virtual COM
port, so connecting the Nucleo USB to the Pi gives `/dev/ttyACM0` without extra
wiring. To use the Pi GPIO UART instead, choose USART1 or USART6 and connect
TX→RX, RX→TX and GND at 3.3 V logic.

## STM32CubeIDE setup

Create a project for **NUCLEO-F446RE** and keep the default 180 MHz clock tree,
then in the `.ioc`:

1. **I2C1**: I2C mode, Fast Mode, 400 kHz, pins PB8/PB9 (see wiring notes for
   the Kinect cable).
2. **USART2**: Asynchronous, **460800** baud, 8-N-1. Under *DMA Settings*, add
   `USART2_TX` (normal mode, byte width). Under *NVIC*, enable the USART2 global
   interrupt (the DMA stream interrupt is enabled automatically).
3. **TIM2**: Clock Source = Internal Clock. Leave prescaler/period as they are;
   `imu_clock_init()` sets them to 1 MHz / 32 bits from the real APB1 clock.
4. Generate code. Copy `imu/Inc/*.h` into `Core/Inc` and `imu/Src/*.c` into
   `Core/Src` (or add `imu/` as a linked source folder and include path).

Then add to `Core/Src/main.c`:

```c
/* USER CODE BEGIN Includes */
#include "imu_app.h"
/* USER CODE END Includes */

  /* USER CODE BEGIN 2 */
  /* Robot must be still for ~4 s here: gyro bias of each IMU is measured. */
  const imu_app_config_t imu_cfg = {
    .sensors = {
      [IMU_ID_BODY]   = { .hi2c = &hi2c1, .addr7 = MPU6050_ADDR_AD0_LOW },
      [IMU_ID_KINECT] = { .hi2c = &hi2c1, .addr7 = MPU6050_ADDR_AD0_HIGH },
    },
    .sensor_count = 2,
    .huart = &huart2,
    .htim_us = &htim2,
  };
  if (imu_app_init(&imu_cfg) != HAL_OK) {
    Error_Handler();
  }
  /* USER CODE END 2 */

  while (1)
  {
    /* USER CODE BEGIN 3 */
    imu_app_poll();
  }
  /* USER CODE END 3 */
```

`imu_app_poll()` does not block. Between samples it returns at once, so other
firmware tasks can share the main loop. Each sample costs about 0.4 ms of
blocking I2C per IMU.

`imu_app_init()` returns an error in any of these cases for either IMU:

- it does not answer;
- `WHO_AM_I` is not `0x68` (clones such as the MPU-6500 report `0x70`);
- the robot moved during all three 2-second gyro calibration attempts.

An IMU that initialised keeps running even if the other one failed. The example
above still halts in `Error_Handler()` so a wiring fault is noticed on the bench.
`imu_app_stats(id)->online` tells you which IMU failed.

## Serial protocol (version 1)

The authoritative layout is in [imu/Inc/imu_packet.h](imu/Inc/imu_packet.h).
It is little-endian and 58 bytes per IMU frame:

```text
AA 55 | ver=1 | type=0x01 | len=49 | seq u16 | imu_id u8, timestamp u64, ax ay az gx gy gz qx qy qz qw (f32) | CRC16
```

- CRC-16/CCITT-FALSE (poly `0x1021`, init `0xFFFF`) over everything after the
  sync bytes up to the end of the payload. Python: `binascii.crc_hqx(data, 0xFFFF)`.
- `seq` counts separately for each `imu_id`. A gap in one IMU's sequence means
  one of its samples was dropped, either in the firmware or on the link.
- Each IMU has one waiting frame. When both IMUs produce a sample at the same
  moment, one frame is sent while the other waits, and they alternate fairly.
  A frame is dropped only if it is still waiting when that IMU's next sample
  arrives.
- 2 IMUs × 200 Hz × 58 bytes is about 232 kbit/s on the wire, so 460800 baud
  leaves about 2× headroom. Use 921600 if more STM32 data joins the link.
- Other STM32 data for the same bridge must use new `msg_type` values with the
  same header and CRC, so that one parser can demultiplex the stream.
  `FrameParser` already passes unknown types through as `RawFrame`.

Bench check from a computer or the Pi (requires `pip install pyserial`):

```bash
python firmware/stm32/tools/stm32_frames.py /dev/ttyACM0 --baud 460800
```

Each line is tagged `body` or `kinect`. With a board lying flat and still, it
should show `az ≈ +9.8`, `g ≈ 0`, and `q ≈ (0, 0, 0, 1)`. Tilt the Kinect and
only the `kinect` lines should change.

## Tuning

Constants at the top of [imu/Src/imu_app.c](imu/Src/imu_app.c):

| Constant | Default | Effect |
| --- | --- | --- |
| `IMU_MAHONY_KP` | 0.5 | Higher means faster gravity correction but more sensitivity to vibration |
| `IMU_MAHONY_KI` | 0.0 | Above 0 slowly corrects residual gyro bias |
| `IMU_MAHONY_ACCEL_GATE` | 0.15 | Ignore accel while \|a\| is outside 0.85–1.15 g, for example while the base accelerates |
| `MPU6050_SMPLRT_DIV` | 4 | 200 Hz output (in `mpu6050.h`) |

## Validation

Host tests compile the portable C modules with the computer's C compiler and
check them against the Python decoder:

```bash
cd firmware/stm32/tests && python -m unittest -v test_stm32_imu
```

They cover four things:

- Level-still stability, initial tilt from gravity, convergence after a tilt,
  yaw integration and accel gating.
- The CRC check value.
- Decoding interleaved frames from both IMUs.
- Byte-for-byte agreement between the C encoder and the Python decoder.
- Resynchronisation after noise or corruption.

They do not establish sensor accuracy, timing, or behaviour on the Nucleo.
Before trusting the data, someone still has to:

- build in STM32CubeIDE,
- check that `az ≈ 9.81 m/s²` when flat,
- rotate the board 90° about each axis and check the matching gyro sign and
  quaternion,
- confirm 200 Hz per IMU with no `seq` gaps over several minutes, including
  over the Kinect cable.
