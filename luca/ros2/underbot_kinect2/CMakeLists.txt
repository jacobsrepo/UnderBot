cmake_minimum_required(VERSION 3.10)
project(underbot_kinect2)

if(CMAKE_COMPILER_IS_GNUCXX OR CMAKE_CXX_COMPILER_ID MATCHES "Clang")
  add_compile_options(-O3 -Wall -Wextra)
endif()

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(sensor_msgs REQUIRED)
find_package(PkgConfig REQUIRED)
pkg_check_modules(FREENECT2 REQUIRED freenect2)

add_executable(kinect2_node src/kinect2_node.cpp)
target_include_directories(kinect2_node PRIVATE ${FREENECT2_INCLUDE_DIRS})
target_link_directories(kinect2_node PRIVATE ${FREENECT2_LIBRARY_DIRS})
target_link_libraries(kinect2_node ${FREENECT2_LIBRARIES} turbojpeg)
ament_target_dependencies(kinect2_node rclcpp sensor_msgs)

install(TARGETS kinect2_node
  DESTINATION lib/${PROJECT_NAME}
)

ament_package()
