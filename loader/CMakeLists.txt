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
  src/vk_draw_size.c
  src/vk_astc.c
  src/vk_watch.c
  src/frame_dump.c
  src/vk_follow.c
  src/fsr3_game.c
  src/frame_gen.c
  src/fsr1.c
  src/astc.c
  src/title_logo.c
  src/title_logo.S
  src/debugger.c
  src/perf.c
  src/render_options.c
  src/prefetch.c
  src/jni.c
  src/apk.c
  src/android_app.c
  src/input.c
  src/gamepad.c
  src/sdk.c
  src/gate_key.c
  src/audio_sl.c
  src/audio_out.c
  src/cclive.c
  src/video_player.c
  src/asm_sysv.S
)

set_source_files_properties(src/title_logo.S PROPERTIES INCLUDE_DIRECTORIES "${CMAKE_CURRENT_SOURCE_DIR}/assets"
  OBJECT_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/assets/title_logo.bin")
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
target_link_libraries(drloader PRIVATE synchronization bcrypt ws2_32 user32 gdi32 psapi winmm avrt ole32 mfuuid)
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

# --draw-size on the real driver, without the game: cmake --build build/loader --target draw_size_test. See docs/window.md.
list(REMOVE_ITEM TEST_SOURCES src/window.c)
add_executable(draw_size_test EXCLUDE_FROM_ALL tests/draw_size_test.c ${TEST_SOURCES})
foreach(PROPERTY COMPILE_DEFINITIONS COMPILE_OPTIONS INCLUDE_DIRECTORIES LINK_LIBRARIES)
  get_target_property(VALUE drloader ${PROPERTY})
  set_target_properties(draw_size_test PROPERTIES ${PROPERTY} "${VALUE}")
endforeach()

# FSR 3.1 is C++ (AMD's): without a C++ compiler the modes fsr3-* go over to FSR 1. Its tests without the game, on request:
# cmake --build build/loader --target fsr3_test frame_dump_test. See docs/fsr3.md.
# It has to be the C++ compiler of the C compiler: check_language() alone takes the first c++ on PATH (a MinGW g++, say),
# whose objects do not link with ours.
if(NOT DEFINED CMAKE_CXX_COMPILER AND NOT DEFINED ENV{CXX})
  cmake_path(GET CMAKE_C_COMPILER PARENT_PATH CC_DIR)
  find_program(CC_DIR_CLANGXX NAMES clang++ PATHS "${CC_DIR}" NO_DEFAULT_PATH)
  if(CC_DIR_CLANGXX)
    set(CMAKE_CXX_COMPILER "${CC_DIR_CLANGXX}" CACHE FILEPATH "C++ compiler")
  endif()
endif()
include(CheckLanguage)
check_language(CXX)
if(CMAKE_CXX_COMPILER)
  enable_language(CXX)
  add_library(fsr3 STATIC fsr3/ffx_vk.cpp fsr3/fsr3_vk.cpp fsr3/framegen_vk.cpp fsr3/amd/src/ffx_fsr3upscaler.cpp
    fsr3/amd/src/ffx_opticalflow.cpp fsr3/amd/src/ffx_frameinterpolation.cpp fsr3/amd/src/ffx_object_management.cpp fsr3/amd/src/ffx_assert.cpp fsr3/amd/src/ffx_message.cpp)
  set_source_files_properties(fsr3/amd/src/ffx_fsr3upscaler.cpp fsr3/amd/src/ffx_opticalflow.cpp fsr3/amd/src/ffx_frameinterpolation.cpp
    fsr3/amd/src/ffx_object_management.cpp fsr3/amd/src/ffx_assert.cpp
    fsr3/amd/src/ffx_message.cpp PROPERTIES COMPILE_OPTIONS -w)  # AMD's, unchanged
  target_compile_features(fsr3 PUBLIC cxx_std_17)
  target_compile_definitions(fsr3 PUBLIC _CRT_SECURE_NO_WARNINGS)
  target_compile_options(fsr3 PRIVATE -O2 -fno-exceptions -fno-rtti -Wall -Wextra -Wno-missing-field-initializers -Wno-missing-braces)
  target_include_directories(fsr3 PUBLIC "${VK_INCLUDE}" fsr3 fsr3/amd fsr3/amd/src)
  target_link_libraries(drloader PRIVATE fsr3)
  target_compile_definitions(drloader PRIVATE DR_FSR3)
  add_executable(fsr3_test EXCLUDE_FROM_ALL tests/fsr3_test.cpp)
  target_compile_options(fsr3_test PRIVATE -O2 -Wno-missing-braces)
  target_link_libraries(fsr3_test PRIVATE fsr3 "${VK_INCLUDE}/../Lib/vulkan-1.lib" user32)
  add_executable(frame_dump_test EXCLUDE_FROM_ALL tests/frame_dump_test.cpp src/frame_dump.c src/vk_follow.c src/fsr3_game.c)
  target_compile_features(frame_dump_test PRIVATE cxx_std_17)
  target_compile_definitions(frame_dump_test PRIVATE _CRT_SECURE_NO_WARNINGS NOMINMAX DR_FSR3)
  target_include_directories(frame_dump_test PRIVATE "${VK_INCLUDE}")
  target_link_libraries(frame_dump_test PRIVATE fsr3 "${VK_INCLUDE}/../Lib/vulkan-1.lib")
  add_executable(framegen_test EXCLUDE_FROM_ALL tests/framegen_test.cpp)
  target_compile_options(framegen_test PRIVATE -O2 -Wno-missing-braces -Wno-missing-field-initializers)
  target_link_libraries(framegen_test PRIVATE fsr3 "${VK_INCLUDE}/../Lib/vulkan-1.lib" user32 gdi32)
  # --frame-generation in a small window, without the game: cmake --build build/loader --target frame_gen_test
  add_executable(frame_gen_test EXCLUDE_FROM_ALL tests/frame_gen_test.c ${TEST_SOURCES})
  foreach(PROPERTY COMPILE_DEFINITIONS COMPILE_OPTIONS INCLUDE_DIRECTORIES LINK_LIBRARIES)
    get_target_property(VALUE drloader ${PROPERTY})
    set_target_properties(frame_gen_test PROPERTIES ${PROPERTY} "${VALUE}")
  endforeach()
  add_executable(pace_test EXCLUDE_FROM_ALL tests/pace_test.cpp)
  target_compile_features(pace_test PRIVATE cxx_std_17)
  target_compile_definitions(pace_test PRIVATE _CRT_SECURE_NO_WARNINGS)
  target_include_directories(pace_test PRIVATE "${VK_INCLUDE}")
  target_link_libraries(pace_test PRIVATE "${VK_INCLUDE}/../Lib/vulkan-1.lib" user32 winmm)
endif()
