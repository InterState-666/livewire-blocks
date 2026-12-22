// What the block's plug-in tells the engine that loads it (include/isvf/Block.hpp: Info), from block.json
// (blocks.py template params writes block_params.inc and block_input.h at build time). Keep this file as it is.
// SPDX-License-Identifier: MPL-2.0
#include <isvf/Block.hpp>

namespace {
const isvf::block::ParamInfo kParams[] = {
#include "block_params.inc"
};
const isvf::block::Info kInfo{isvf::block::kApi, ISVF_BLOCK_ID, ISVF_BLOCK_VERSION, ISVF_BLOCK_HAS_INPUT,
                              (int)(sizeof kParams / sizeof *kParams), kParams};
} // namespace

extern "C" ISVF_BLOCK_EXPORT const isvf::block::Info *isvf_block_info() { return &kInfo; }
