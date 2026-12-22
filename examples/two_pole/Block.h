// SPDX-License-Identifier: MPL-2.0
#pragma once
#include "isvf/Block.hpp"
#include <cstdint>

// 12 dB a octave: low pass, band pass, high pass or notch, with key tracking and a soft drive before it
class TwoPole final : public isvf::block::Block {
public:
    void prepare(double sampleRate, int, int) override { sr_ = sampleRate; }
    void reset(uint32_t) override;
    void note(float pitch, float, bool) override { pitch_ = pitch; }
    void control(const float *params, const float *mods) override;
    void process(const float *const *in, float *const *out, int n) override;
    int picture(float *state, int n) const override;

private:
    double sr_ = 48000.0;
    float pitch_ = 60.f, g_ = 0.f, gTo_ = 0.f, k_ = 2.f, kTo_ = 2.f, drive_ = 0.f;
    int mode_ = 0;
    bool fresh_ = true;
    float s1_[2] = {}, s2_[2] = {};
};
