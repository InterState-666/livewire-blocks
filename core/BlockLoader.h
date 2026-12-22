// Version 2: blocks from outside the framework, built with isvf_add_block as plug-ins (<name>.isvfblock.so, made from
// tools/block-template). BlockLoader opens one, checks what it says of itself (include/isvf/Block.hpp: Info) and makes
// its Block. Off the audio thread only: opening reads a file and reserves memory.
// SPDX-License-Identifier: MPL-2.0
#pragma once
#include <isvf/Block.hpp>
#include <memory>
#include <string>
#include <vector>

namespace isvf::block {

class Loaded {
public:
    // null, and why in `why`, when the file can't be opened, isn't a block, was built for another kApi or says
    // something of itself that can't be so (a default outside its range, no id...)
    static std::unique_ptr<Loaded> open(const std::string &path, std::string &why);
    ~Loaded();
    Loaded(const Loaded &) = delete;
    Loaded &operator=(const Loaded &) = delete;

    const Info &info() const { return *info_; }
    const std::string &path() const { return path_; }
    int param(const char *id) const; // its number in control()'s params, -1: none
    std::unique_ptr<Block> make() const; // one more of it (each voice has its own)

private:
    Loaded() = default;
    void *handle_ = nullptr;
    const Info *info_ = nullptr;
    Create create_ = nullptr;
    std::string path_;
};

// A block packaged (isvf_add_block's <name>_package): a folder <name>.isvfblock holding block.json, faces/, golden/,
// its licence and bin/<platform>/<name>.isvfblock.so for each platform it was built for. The platform this engine is
// ("macos-arm64", "macos-x86_64", "linux-x86_64", "linux-arm64", "windows-x86_64"...)
const char *platform();
// the plug-in a package holds for this platform; "" and why when it has none, or its block.json doesn't name the block
// the plug-in is (checked once the plug-in is open: packageMatches)
std::string packagePlugin(const std::string &package, std::string &why);
bool packageMatches(const std::string &package, const Loaded &l, std::string &why);

// every plug-in in a folder (not its subfolders), and every package (<name>.isvfblock folders), and a line for each
// that was refused
std::vector<std::unique_ptr<Loaded>> loadFolder(const std::string &folder, std::vector<std::string> &refused);

} // namespace isvf::block
