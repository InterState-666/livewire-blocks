// The example block: a sine oscillator with a wavefolder (vendor.osc.sine_fold). Replace it with your own; keep the
// interface (include/isvf/Block.hpp) and the parameter order of block.json.
// SPDX-License-Identifier: MPL-2.0
#pragma once
#include "isvf/Block.hpp"

class SineFold final : public isvf::block::Block {
public:
    void prepare(double sampleRate, int maxBlock, int maxUnison) override;
    void reset(uint32_t seed) override;
    void note(float pitch, float velocity, bool gate) override;
    void control(const float *params, const float *mods) override;
    void process(const float *const *in, float *const *out, int n) override;
    int picture(float *state, int n) const override;

private:
    double sr_ = 48000.0;
    float pitch_ = 60.f;
    double phase_ = 0.0, step_ = 0.0;
    float level_ = 0.f, levelTo_ = 0.f, gain_ = 1.f, gainTo_ = 1.f, fm_ = 0.f;
    int shape_ = 0;
    bool fresh_ = true;
    static float fold(int shape, float x, float g);
};
