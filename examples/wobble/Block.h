// SPDX-License-Identifier: MPL-2.0
#pragma once
#include "isvf/Block.hpp"
#include <cstdint>

// A modulator: out[0] (and out[1]) is its value, -1 .. 1. Sine, triangle, saw, square, random steps or smooth
// random; it starts at PHASE on each note, or anywhere (the seed's) when free
class Wobble final : public isvf::block::Block {
public:
    void prepare(double sampleRate, int, int) override { sr_ = sampleRate; }
    void reset(uint32_t seed) override;
    void control(const float *params, const float *mods) override;
    void process(const float *const *in, float *const *out, int n) override;
    int picture(float *state, int n) const override;

private:
    double sr_ = 48000.0, phase_ = 0.0, step_ = 0.0;
    float depth_ = 1.f, from_ = 0.f, to_ = 0.f;
    int shape_ = 0;
    uint32_t rng_ = 1;
    bool fresh_ = true;
    float next();
    float wave(double ph) const;
};
