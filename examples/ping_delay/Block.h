// SPDX-License-Identifier: MPL-2.0
#pragma once
#include "isvf/Block.hpp"
#include <cstdint>
#include <vector>

// a delay whose echoes cross from left to right and back, darker each time round as TONE says
class PingDelay final : public isvf::block::Block {
public:
    void prepare(double sampleRate, int maxBlock, int maxUnison) override;
    void reset(uint32_t seed) override;
    void control(const float *params, const float *mods) override;
    void process(const float *const *in, float *const *out, int n) override;
    int picture(float *state, int n) const override;

private:
    double sr_ = 48000.0;
    std::vector<float> line_[2];
    int at_ = 0, size_ = 1;
    float time_ = 0.f, timeTo_ = 0.f, fb_ = 0.f, mix_ = 0.f, damp_ = 0.f, lp_[2] = {};
    bool fresh_ = true;
    float read(int c, float delay) const;
};
