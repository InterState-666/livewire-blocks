# isvf_add_block(<name> [SOURCES <files>]): builds a catalog block made from tools/block-template (docs/BLOCK_TEMPLATE.md)
# from the folder that calls it: the block as a library (<name>) and as a plug-in the engine loads (<name>_plugin:
# <name>.isvfblock.so), its checks (<name>_tests, run by ctest as <name>_dsp, <name>_manifest and <name>_load) and
# the parameter table the checks read, written from block.json at build time.
# SPDX-License-Identifier: MPL-2.0
get_filename_component(ISVF_BLOCK_ROOT "${CMAKE_CURRENT_LIST_DIR}/.." ABSOLUTE)
find_package(Python3 COMPONENTS Interpreter REQUIRED)
enable_testing()

function(isvf_add_block name)
    cmake_parse_arguments(B "" "" "SOURCES" ${ARGN})
    if(NOT B_SOURCES)
        set(B_SOURCES Block.cpp)
    endif()
    if(MSVC) # (clang-cl)
        set(ISVF_FORCE_INCLUDE "/FI")
        add_compile_definitions(_USE_MATH_DEFINES) # (M_PI, for the blocks people write)
    else()
        set(ISVF_FORCE_INCLUDE "-include;")
    endif()
    set(dir ${CMAKE_CURRENT_SOURCE_DIR})
    set(gen ${CMAKE_CURRENT_BINARY_DIR}/${name}_gen)
    add_custom_command(OUTPUT ${gen}/block_params.inc ${gen}/block_input.h
        COMMAND ${Python3_EXECUTABLE} ${ISVF_BLOCK_ROOT}/tools/blocks/blocks.py template params ${dir} ${gen}
        DEPENDS ${dir}/block.json ${ISVF_BLOCK_ROOT}/tools/blocks/blocks.py VERBATIM)
    add_library(${name} STATIC ${B_SOURCES})
    target_include_directories(${name} PUBLIC ${ISVF_BLOCK_ROOT}/include ${dir})
    target_compile_features(${name} PUBLIC cxx_std_20)
    add_executable(${name}_tests ${ISVF_BLOCK_ROOT}/tools/block-template/tests/block_tests.cpp ${gen}/block_params.inc ${gen}/block_input.h)
    target_include_directories(${name}_tests PRIVATE ${gen})
    target_compile_options(${name}_tests PRIVATE ${ISVF_FORCE_INCLUDE}${gen}/block_input.h)
    # (whole-archive: the block's ISVF_BLOCK() is the only thing that names it)
    target_link_libraries(${name}_tests PRIVATE $<LINK_LIBRARY:WHOLE_ARCHIVE,${name}>)
    # the block as a plug-in the engine loads (core/BlockLoader): its code and the table isvf_block_info() gives
    add_library(${name}_plugin MODULE ${B_SOURCES} ${ISVF_BLOCK_ROOT}/tools/block-template/export.cpp ${gen}/block_params.inc ${gen}/block_input.h)
    target_include_directories(${name}_plugin PRIVATE ${ISVF_BLOCK_ROOT}/include ${dir} ${gen})
    target_compile_features(${name}_plugin PRIVATE cxx_std_20)
    target_compile_options(${name}_plugin PRIVATE ${ISVF_FORCE_INCLUDE}${gen}/block_input.h)
    set_target_properties(${name}_plugin PROPERTIES PREFIX "" OUTPUT_NAME ${name} SUFFIX ".isvfblock.so" CXX_VISIBILITY_PRESET hidden)
    add_test(NAME ${name}_dsp COMMAND ${name}_tests ${dir}/golden)
    # the plug-in as the engine opens it, against the block linked in
    add_executable(${name}_load ${ISVF_BLOCK_ROOT}/tools/block-template/tests/load_test.cpp ${ISVF_BLOCK_ROOT}/core/BlockLoader.cpp ${gen}/block_params.inc ${gen}/block_input.h)
    target_include_directories(${name}_load PRIVATE ${gen} ${ISVF_BLOCK_ROOT}/core)
    target_compile_options(${name}_load PRIVATE ${ISVF_FORCE_INCLUDE}${gen}/block_input.h)
    target_link_libraries(${name}_load PRIVATE $<LINK_LIBRARY:WHOLE_ARCHIVE,${name}> ${CMAKE_DL_LIBS})
    add_dependencies(${name}_load ${name}_plugin)
    add_test(NAME ${name}_load COMMAND ${name}_load $<TARGET_FILE:${name}_plugin>)
    # the package (core/BlockLoader.h): <name>.isvfblock/ with block.json, faces, golden files, licence and
    # bin/<platform>/<name>.isvfblock.so; what is handed to a synth's Blocks folder
    string(TOLOWER "${CMAKE_SYSTEM_NAME}" os)
    if(os STREQUAL "darwin")
        set(os macos)
    endif()
    if(CMAKE_OSX_ARCHITECTURES)
        set(arch ${CMAKE_OSX_ARCHITECTURES})
    else()
        set(arch ${CMAKE_SYSTEM_PROCESSOR})
    endif()
    string(TOLOWER "${arch}" arch)
    if(arch MATCHES "^(arm64|aarch64)$")
        set(arch arm64)
    elseif(arch MATCHES "^(x86_64|amd64)$")
        set(arch x86_64)
    endif()
    set(pkg ${CMAKE_CURRENT_BINARY_DIR}/${name}.isvfblock)
    add_custom_target(${name}_package ALL
        COMMAND ${CMAKE_COMMAND} -E rm -rf ${pkg}
        COMMAND ${CMAKE_COMMAND} -E make_directory ${pkg}/bin/${os}-${arch}
        COMMAND ${CMAKE_COMMAND} -E copy ${dir}/block.json ${pkg}/block.json
        COMMAND ${CMAKE_COMMAND} -E copy_directory ${dir}/faces ${pkg}/faces
        COMMAND ${CMAKE_COMMAND} -E copy_directory ${dir}/golden ${pkg}/golden
        COMMAND ${CMAKE_COMMAND} -E copy $<TARGET_FILE:${name}_plugin> ${pkg}/bin/${os}-${arch}/
        DEPENDS ${name}_plugin VERBATIM)
    foreach(lic LICENSE LICENSE.txt LICENSE.md COPYING) # (the block's own licence file, if it has one; block.json names it)
        if(EXISTS ${dir}/${lic})
            add_custom_command(TARGET ${name}_package POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy ${dir}/${lic} ${pkg}/${lic} VERBATIM)
        endif()
    endforeach()
    if(ISVF_BLOCKS_OUT) # (the block library's build: every package together, as a synth's Blocks folder has them)
        add_custom_command(TARGET ${name}_package POST_BUILD
            COMMAND ${CMAKE_COMMAND} -E rm -rf ${ISVF_BLOCKS_OUT}/${name}.isvfblock
            COMMAND ${CMAKE_COMMAND} -E copy_directory ${pkg} ${ISVF_BLOCKS_OUT}/${name}.isvfblock VERBATIM)
    endif()
    add_dependencies(${name}_load ${name}_package)
    add_test(NAME ${name}_package COMMAND ${name}_load ${pkg})
    add_test(NAME ${name}_manifest COMMAND ${Python3_EXECUTABLE} ${ISVF_BLOCK_ROOT}/tools/blocks/blocks.py template check ${dir})
    file(MAKE_DIRECTORY ${dir}/golden)
endfunction()
