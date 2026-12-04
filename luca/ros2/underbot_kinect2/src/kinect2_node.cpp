#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <memory>
#include <string>
#include <vector>

#include <libfreenect2/frame_listener_impl.h>
#include <libfreenect2/libfreenect2.hpp>
#include <libfreenect2/logger.h>
#include <libfreenect2/packet_pipeline.h>
#include <libfreenect2/registration.h>

#include <rclcpp/rclcpp.hpp>
#include <turbojpeg.h>
#include <sensor_msgs/msg/camera_info.hpp>
#include <sensor_msgs/msg/compressed_image.hpp>
#include <sensor_msgs/msg/image.hpp>
#include <sensor_msgs/msg/point_cloud2.hpp>
#include <sensor_msgs/msg/point_field.hpp>

class Kinect2Node : public rclcpp::Node {
public:
  Kinect2Node() : Node("kinect2_node") {
    this->declare_parameter<std::string>("frame_id", "camera_optical_frame");
    this->declare_parameter<double>("target_fps", 10.0);
    this->declare_parameter<bool>("publish_pointcloud", true);
    this->declare_parameter<int>("pointcloud_stride", 2);
    this->declare_parameter<bool>("publish_ir", true);

    frame_id_ = this->get_parameter("frame_id").as_string();
    target_fps_ = std::max(1.0, this->get_parameter("target_fps").as_double());
    publish_pc_ = this->get_parameter("publish_pointcloud").as_bool();
    pc_stride_ = std::max(1, static_cast<int>(this->get_parameter("pointcloud_stride").as_int()));
    publish_ir_ = this->get_parameter("publish_ir").as_bool();

    auto qos = rclcpp::QoS(rclcpp::KeepLast(5)).reliable();
    rgb_pub_ = this->create_publisher<sensor_msgs::msg::Image>("/camera/image_raw", qos);
    rgb_comp_pub_ = this->create_publisher<sensor_msgs::msg::CompressedImage>("/camera/image_raw/compressed", qos);
    tj_handle_ = tjInitCompress();
    rgb_info_pub_ = this->create_publisher<sensor_msgs::msg::CameraInfo>("/camera/camera_info", qos);
    depth_pub_ = this->create_publisher<sensor_msgs::msg::Image>("/camera/depth/image_raw", qos);
    depth_info_pub_ = this->create_publisher<sensor_msgs::msg::CameraInfo>("/camera/depth/camera_info", qos);
    if (publish_ir_) {
      ir_pub_ = this->create_publisher<sensor_msgs::msg::Image>("/camera/ir/image_raw", qos);
    }
    if (publish_pc_) {
      pc_pub_ = this->create_publisher<sensor_msgs::msg::PointCloud2>("/camera/points", qos);
    }

    libfreenect2::setGlobalLogger(nullptr);
    if (freenect2_.enumerateDevices() == 0) {
      throw std::runtime_error("No Kinect v2 device found via libfreenect2!");
    }
    std::string serial = freenect2_.getDefaultDeviceSerialNumber();
    RCLCPP_INFO(this->get_logger(), "Opening Kinect v2 serial=%s", serial.c_str());

    auto *pipeline = new libfreenect2::CpuPacketPipeline();
    dev_ = freenect2_.openDevice(serial, pipeline);
    if (!dev_) {
      throw std::runtime_error("Failed to open Kinect v2 device!");
    }

    int types = libfreenect2::Frame::Color | libfreenect2::Frame::Ir | libfreenect2::Frame::Depth;
    listener_ = std::make_unique<libfreenect2::SyncMultiFrameListener>(types);
    dev_->setColorFrameListener(listener_.get());
    dev_->setIrAndDepthFrameListener(listener_.get());

    if (!dev_->start()) {
      throw std::runtime_error("Failed to start Kinect v2 streams!");
    }

    ir_params_ = dev_->getIrCameraParams();
    color_params_ = dev_->getColorCameraParams();
    registration_ = std::make_unique<libfreenect2::Registration>(ir_params_, color_params_);

    RCLCPP_INFO(
        this->get_logger(),
        "Kinect v2 streaming started (frame_id=%s, target_fps=%.1f, fx=%.1f, fy=%.1f)",
        frame_id_.c_str(), target_fps_, ir_params_.fx, ir_params_.fy);
  }

  ~Kinect2Node() override {
    if (tj_handle_) { tjDestroy(tj_handle_); }
    if (dev_) {
      dev_->stop();
      dev_->close();
    }
  }

  void spin_frames() {
    libfreenect2::FrameMap frames;
    libfreenect2::Frame undistorted(512, 424, 4);
    libfreenect2::Frame registered(512, 424, 4);

    const auto min_period = std::chrono::duration<double>(1.0 / target_fps_);
    auto last_pub = std::chrono::steady_clock::now() - min_period;

    while (rclcpp::ok()) {
      if (!listener_->waitForNewFrame(frames, 2000)) {
        RCLCPP_WARN_THROTTLE(this->get_logger(), *this->get_clock(), 5000, "Waiting for Kinect v2 frames...");
        rclcpp::spin_some(this->shared_from_this());
        continue;
      }

      auto now_steady = std::chrono::steady_clock::now();
      if ((now_steady - last_pub) < min_period) {
        listener_->release(frames);
        rclcpp::spin_some(this->shared_from_this());
        continue;
      }
      last_pub = now_steady;

      libfreenect2::Frame *rgb = frames[libfreenect2::Frame::Color];
      libfreenect2::Frame *ir = frames[libfreenect2::Frame::Ir];
      libfreenect2::Frame *depth = frames[libfreenect2::Frame::Depth];

      if (rgb && depth) {
        registration_->apply(rgb, depth, &undistorted, &registered);
        auto stamp = this->get_clock()->now();
        publish_registered_rgb(registered, stamp);
        publish_compressed_rgb(registered, stamp);
        publish_depth(undistorted, stamp);
        publish_cam_info(stamp);
        if (publish_ir_ && ir) {
          publish_ir(ir, stamp);
        }
        if (publish_pc_ && pc_pub_->get_subscription_count() > 0) {
          publish_pointcloud(undistorted, registered, stamp);
        }
      }

      listener_->release(frames);
      rclcpp::spin_some(this->shared_from_this());
    }
  }

private:
  void publish_compressed_rgb(const libfreenect2::Frame &reg, const rclcpp::Time &stamp) {
    if (!tj_handle_) return;
    unsigned char *jpeg_buf = nullptr;
    unsigned long jpeg_size = 0;
    if (tjCompress2(
            tj_handle_, reg.data, 512, 512 * 4, 424, TJPF_BGRX,
            &jpeg_buf, &jpeg_size, TJSAMP_420, 75, TJFLAG_FASTDCT) == 0 &&
        jpeg_buf && jpeg_size > 0) {
      sensor_msgs::msg::CompressedImage msg;
      msg.header.stamp = stamp;
      msg.header.frame_id = frame_id_;
      msg.format = "jpeg";
      msg.data.assign(jpeg_buf, jpeg_buf + jpeg_size);
      rgb_comp_pub_->publish(msg);
    }
    if (jpeg_buf) {
      tjFree(jpeg_buf);
    }
  }

  void publish_registered_rgb(const libfreenect2::Frame &reg, const rclcpp::Time &stamp) {
    sensor_msgs::msg::Image msg;
    msg.header.stamp = stamp;
    msg.header.frame_id = frame_id_;
    msg.height = 424;
    msg.width = 512;
    msg.encoding = "bgr8";
    msg.is_bigendian = false;
    msg.step = 512 * 3;
    msg.data.resize(512 * 424 * 3);

    const uint8_t *src = reg.data;
    uint8_t *dst = msg.data.data();
    const size_t n = 512 * 424;
    for (size_t i = 0; i < n; ++i) {
      dst[i * 3 + 0] = src[i * 4 + 0];
      dst[i * 3 + 1] = src[i * 4 + 1];
      dst[i * 3 + 2] = src[i * 4 + 2];
    }
    rgb_pub_->publish(msg);
  }

  void publish_depth(const libfreenect2::Frame &undist, const rclcpp::Time &stamp) {
    sensor_msgs::msg::Image msg;
    msg.header.stamp = stamp;
    msg.header.frame_id = frame_id_;
    msg.height = 424;
    msg.width = 512;
    msg.encoding = "16UC1";
    msg.is_bigendian = false;
    msg.step = 512 * 2;
    msg.data.resize(512 * 424 * 2);

    const float *src = reinterpret_cast<const float *>(undist.data);
    uint16_t *dst = reinterpret_cast<uint16_t *>(msg.data.data());
    const size_t n = 512 * 424;
    for (size_t i = 0; i < n; ++i) {
      float d = src[i];
      if (!std::isfinite(d) || d <= 0.0f || d > 65535.0f) {
        dst[i] = 0;
      } else {
        dst[i] = static_cast<uint16_t>(std::lround(d));
      }
    }
    depth_pub_->publish(msg);
  }

  void publish_ir(const libfreenect2::Frame *ir, const rclcpp::Time &stamp) {
    sensor_msgs::msg::Image msg;
    msg.header.stamp = stamp;
    msg.header.frame_id = frame_id_;
    msg.height = 424;
    msg.width = 512;
    msg.encoding = "16UC1";
    msg.is_bigendian = false;
    msg.step = 512 * 2;
    msg.data.resize(512 * 424 * 2);

    const float *src = reinterpret_cast<const float *>(ir->data);
    uint16_t *dst = reinterpret_cast<uint16_t *>(msg.data.data());
    const size_t n = 512 * 424;
    for (size_t i = 0; i < n; ++i) {
      float v = src[i];
      if (!std::isfinite(v) || v <= 0.0f) {
        dst[i] = 0;
      } else if (v > 65535.0f) {
        dst[i] = 65535;
      } else {
        dst[i] = static_cast<uint16_t>(std::lround(v));
      }
    }
    ir_pub_->publish(msg);
  }

  void publish_cam_info(const rclcpp::Time &stamp) {
    sensor_msgs::msg::CameraInfo info;
    info.header.stamp = stamp;
    info.header.frame_id = frame_id_;
    info.width = 512;
    info.height = 424;
    info.distortion_model = "plumb_bob";
    info.d = {ir_params_.k1, ir_params_.k2, ir_params_.p1, ir_params_.p2, ir_params_.k3};
    info.k = {ir_params_.fx, 0.0, ir_params_.cx,
              0.0, ir_params_.fy, ir_params_.cy,
              0.0, 0.0, 1.0};
    info.r = {1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0};
    info.p = {ir_params_.fx, 0.0, ir_params_.cx, 0.0,
              0.0, ir_params_.fy, ir_params_.cy, 0.0,
              0.0, 0.0, 1.0, 0.0};
    rgb_info_pub_->publish(info);
    depth_info_pub_->publish(info);
  }

  void publish_pointcloud(const libfreenect2::Frame &undist, const libfreenect2::Frame &reg, const rclcpp::Time &stamp) {
    sensor_msgs::msg::PointCloud2 msg;
    msg.header.stamp = stamp;
    msg.header.frame_id = frame_id_;
    msg.height = 1;
    msg.is_bigendian = false;
    msg.is_dense = true;
    msg.point_step = 16;

    msg.fields.resize(4);
    const char *names[4] = {"x", "y", "z", "rgb"};
    uint32_t offsets[4] = {0, 4, 8, 12};
    for (int i = 0; i < 4; ++i) {
      msg.fields[i].name = names[i];
      msg.fields[i].offset = offsets[i];
      msg.fields[i].datatype = sensor_msgs::msg::PointField::FLOAT32;
      msg.fields[i].count = 1;
    }

    std::vector<uint8_t> buf;
    buf.reserve((512 / pc_stride_) * (424 / pc_stride_) * 16);
    uint32_t count = 0;
    for (int r = 0; r < 424; r += pc_stride_) {
      for (int c = 0; c < 512; c += pc_stride_) {
        float x = 0.0f, y = 0.0f, z = 0.0f, rgb_val = 0.0f;
        registration_->getPointXYZRGB(&undist, &reg, r, c, x, y, z, rgb_val);
        if (!std::isfinite(z) || z <= 0.05f || z > 8.0f) {
          continue;
        }
        size_t pos = buf.size();
        buf.resize(pos + 16);
        std::memcpy(buf.data() + pos + 0, &x, 4);
        std::memcpy(buf.data() + pos + 4, &y, 4);
        std::memcpy(buf.data() + pos + 8, &z, 4);
        std::memcpy(buf.data() + pos + 12, &rgb_val, 4);
        ++count;
      }
    }

    msg.width = count;
    msg.row_step = count * 16;
    msg.data = std::move(buf);
    pc_pub_->publish(msg);
  }

  std::string frame_id_;
  double target_fps_{10.0};
  bool publish_pc_{true};
  int pc_stride_{2};
  bool publish_ir_{true};

  libfreenect2::Freenect2 freenect2_;
  libfreenect2::Freenect2Device *dev_{nullptr};
  libfreenect2::Freenect2Device::IrCameraParams ir_params_{};
  libfreenect2::Freenect2Device::ColorCameraParams color_params_{};
  std::unique_ptr<libfreenect2::SyncMultiFrameListener> listener_;
  std::unique_ptr<libfreenect2::Registration> registration_;

  tjhandle tj_handle_{nullptr};
  rclcpp::Publisher<sensor_msgs::msg::Image>::SharedPtr rgb_pub_;
  rclcpp::Publisher<sensor_msgs::msg::CompressedImage>::SharedPtr rgb_comp_pub_;
  rclcpp::Publisher<sensor_msgs::msg::CameraInfo>::SharedPtr rgb_info_pub_;
  rclcpp::Publisher<sensor_msgs::msg::Image>::SharedPtr depth_pub_;
  rclcpp::Publisher<sensor_msgs::msg::CameraInfo>::SharedPtr depth_info_pub_;
  rclcpp::Publisher<sensor_msgs::msg::Image>::SharedPtr ir_pub_;
  rclcpp::Publisher<sensor_msgs::msg::PointCloud2>::SharedPtr pc_pub_;
};

int main(int argc, char **argv) {
  rclcpp::init(argc, argv);
  try {
    auto node = std::make_shared<Kinect2Node>();
    node->spin_frames();
  } catch (const std::exception &e) {
    fprintf(stderr, "Kinect2Node fatal error: %s\n", e.what());
    rclcpp::shutdown();
    return 1;
  }
  rclcpp::shutdown();
  return 0;
}
