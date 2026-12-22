// InterState VST Framework, version 2: the interface every catalog block's DSP is written against (docs/BLOCK_TEMPLATE.md).
// A block is one oscillator, source, filter, shaper, mixer, modulator or effect. Its manifest (block.json) says its
// parameters, ports and faces; this says how the engine runs it:
//
//   prepare(sampleRate, maxBlock, maxUnison)   off the audio thread: the only place memory is reserved
//   reset(seed)                                 a new note on a voice (or the start, for a global block); the seed makes
//                                               its random parts the same every time
//   note(pitch, velocity, gate)                 the note it plays (voice blocks): pitch in semitones, MIDI's 60 = C4.
//                                               Called again before each control() while the note sounds, with the
//                                               pitch as it glides, bends and is modulated: a new pitch, not a new note
//   control(params, mods)                       every kControlEvery samples, before process(): the parameters in the
//                                               manifest's order, as their own values (a choice: its number), and each
//                                               one's modulation, as the same units added on
//   process(in, out, n)                         n <= kControlEvery samples, stereo; in is null for a block with no
//                                               audio input. No allocation, lock, file or wait here
//   picture(state, n)                           the UI thread, read only: what the face's moving picture shows
//
// SPDX-License-Identifier: MPL-2.0
#pragma once
#include <cstdint>

namespace isvf::block {

inline constexpr int kControlEvery = 16; // the engine's control grid, in samples

// What picture() writes: state[0] how the screens draw it (a Picture), state[1] where a marker stands, 0..1 across (below 0:
// none: an LFO's phase, a cutoff), then the values, evenly across. It returns how many it wrote, these two included.
enum Picture : int {
    kPictureLine = 1, // -1..1 about the middle: a wave, a curve of what goes in to what comes out
    kPictureFill = 2, // 0..1 up from the bottom, filled under: a filter's response, a reverb's tail
    kPictureBars = 3, // -1..1, a bar each from the middle: echoes (up: left, down: right)
};
inline constexpr int kPictureHead = 2; // (the kind and the marker, before the values)

class Block {
public:
    virtual ~Block() = default;
    virtual void prepare(double sampleRate, int maxBlock, int maxUnison) = 0;
    virtual void reset(uint32_t seed) = 0;
    virtual void note(float pitch, float velocity, bool gate) { (void)pitch, (void)velocity, (void)gate; }
    virtual void control(const float *params, const float *mods) = 0;
    virtual void process(const float *const *in, float *const *out, int n) = 0;
    virtual int picture(float *state, int n) const { (void)state, (void)n; return 0; } // how many values it wrote
};

using Create = Block *(*)();

// What a block built as a plug-in (isvf_add_block's <name>_plugin) tells the engine that loads it, from its block.json:
// isvf_block_info() gives it. The engine refuses one whose api is not its kApi.
inline constexpr uint32_t kApi = 1;
struct ParamInfo { const char *id; float min, max, def; int type; }; // type: 0 float, 1 int, 2 bool, 3 choice
struct Info {
    uint32_t api;            // kApi when it was built
    const char *id;          // vendor.family.name
    int version;             // blockVersion: a change in its sound changes it
    bool hasInput;           // it takes an audio input (process's in)
    int numParams;
    const ParamInfo *params; // in the manifest's order, as control() takes them
};
using GetInfo = const Info *(*)();

} // namespace isvf::block

#if defined(_WIN32)
#define ISVF_BLOCK_EXPORT __declspec(dllexport)
#else
#define ISVF_BLOCK_EXPORT __attribute__((visibility("default")))
#endif
// One per block, in its .cpp: ISVF_BLOCK(MyBlock) gives the engine (and the block's tests) a way to make one.
#define ISVF_BLOCK(Class) \
    extern "C" ISVF_BLOCK_EXPORT isvf::block::Block *isvf_block_create() { return new Class(); }
