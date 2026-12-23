cmake_minimum_required(VERSION 3.25)
project(drloader C ASM)

set(CMAKE_C_STANDARD 17)
set(CMAKE_C_STANDARD_REQUIRED ON)

if(NOT CMAKE_C_COMPILER_ID STREQUAL "Clang")
  message(FATAL_ERROR "drloader needs clang: it relies on __attribute__((sysv_abi)).")
endif()

add_executable(drloader
  src/main.c
  src/language.c
  src/log.c
  src/crash.c
  src/elf.c
  src/stubs.c
  src/vfs.c
  src/shim_registry.c
  src/shim_mem.c
  src/shim_string.c
  src/shim_stdlib.c
  src/shim_math.c
  src/shim_ctype_wchar.c
  src/shim_printf.c
  src/shim_stdio.c
  src/shim_fs.c
  src/shim_pthread.c
  src/shim_time.c
  src/shim_dl.c
  src/shim_system.c
  src/shim_android.c
  src/shim_net.c
  src/window.c
  src/text_input.c
  src/vulkan.c
  src/vk_astc.c
  src/astc.c
  src/debugger.c
  src/jni.c
  src/apk.c
  src/android_app.c
  src/input.c
  src/gamepad.c
  src/sdk.c
  src/gate_key.c
  src/audio_sl.c
  src/cclive.c
  src/video_player.c
  src/asm_sysv.S
)

target_compile_definitions(drloader PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX _CRT_SECURE_NO_WARNINGS UNICODE _UNICODE)
target_compile_options(drloader PRIVATE
  $<$<COMPILE_LANGUAGE:C>:-Wall -Wextra -Wno-unused-parameter -Wno-unused-function -Wno-sign-compare -Wno-missing-field-initializers -fno-strict-aliasing -mcx16 -g -gcodeview>)
# Vulkan headers only (the loader is opened at run time): VULKAN_SDK or the default SDK path.
if(DEFINED ENV{VULKAN_SDK})
  set(VK_INCLUDE "$ENV{VULKAN_SDK}/Include")
else()
  file(GLOB VK_SDKS "C:/VulkanSDK/*/Include")
  list(SORT VK_SDKS)
  list(GET VK_SDKS -1 VK_INCLUDE)
endif()
message(STATUS "Vulkan headers: ${VK_INCLUDE}")
target_include_directories(drloader PRIVATE "${VK_INCLUDE}")
target_link_libraries(drloader PRIVATE synchronization bcrypt ws2_32 user32 gdi32 psapi winmm ole32 mfuuid)
# Android main thread has an 8 MB stack; give ourselves room, fully committed (see shim_pthread.c).
target_link_options(drloader PRIVATE "SHELL:-Xlinker /STACK:16777216,16777216" -g -Wl,/DEBUG)

# Checks of the libc shims, only built on request: cmake --build build/loader --target libc_test
get_target_property(TEST_SOURCES drloader SOURCES)
list(REMOVE_ITEM TEST_SOURCES src/main.c)
add_executable(libc_test EXCLUDE_FROM_ALL tests/libc_test.c ${TEST_SOURCES})
foreach(PROPERTY COMPILE_DEFINITIONS COMPILE_OPTIONS INCLUDE_DIRECTORIES LINK_LIBRARIES)
  get_target_property(VALUE drloader ${PROPERTY})
  set_target_properties(libc_test PROPERTIES ${PROPERTY} "${VALUE}")
endforeach()
