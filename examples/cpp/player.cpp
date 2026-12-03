// Minimal Rummikub player in C++17 (per-turn mode): parse the JSON turn,
// always draw. Just the I/O skeleton — replace the reply with your strategy.
// Uses the vendored nlohmann/json single header (MIT, see vendor/).
// See docs/PROTOCOL.md for the full protocol.
#include <iostream>

#include "vendor/nlohmann/json.hpp"

using json = nlohmann::json;

int main() {
    json turn;
    std::cin >> turn;  // the whole turn is one JSON document

    // turn["hand"], turn["board"], turn["you_melded"], ... — your algorithm here.
    // Debug output goes to stderr, never stdout:
    std::cerr << "hand has " << turn["hand"].size() << " tiles\n";

    // Reply on stdout: exactly one JSON document. This starter always draws.
    std::cout << json({{"draw", true}}).dump() << std::endl;
    return 0;
}
