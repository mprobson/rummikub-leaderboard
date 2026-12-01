// Minimal Rummikub player in C++ (starter code), using the vendored
// nlohmann/json single header (MIT license, see vendor/nlohmann/json.hpp).
//
// Reads one JSON turn document from stdin, writes one JSON move to stdout.
// Strategy: play the first legal 3-4 tile set found in hand (respecting the
// initial-meld minimum), otherwise draw. Replace the search with your own
// algorithm.
#include <algorithm>
#include <iostream>
#include <string>
#include <vector>

#include "vendor/nlohmann/json.hpp"

using json = nlohmann::json;

static int tile_number(const std::string &t) {
    return t == "JOKER" ? 0 : std::stoi(t.substr(0, t.size() - 1));
}
static int tile_value(const std::string &t) { return t == "JOKER" ? 30 : tile_number(t); }

// A legal run (same color, consecutive numbers, 3-13) or group (same number,
// 3-4 distinct colors); jokers are wild.
static bool is_valid_set(const std::vector<std::string> &ts) {
    int n = (int)ts.size();
    if (n < 3 || n > 13) return false;
    int jokers = 0;
    std::vector<int> nums;
    std::vector<char> cols;
    for (const auto &t : ts) {
        if (t == "JOKER") { jokers++; continue; }
        nums.push_back(tile_number(t));
        cols.push_back(t.back());
    }
    int known = (int)nums.size();
    if (known > 0 && n <= 4) {  // group: one number, distinct colors
        bool same_num = true, distinct = true;
        for (int i = 1; i < known; i++) {
            if (nums[i] != nums[0]) same_num = false;
            for (int j = 0; j < i; j++)
                if (cols[i] == cols[j]) distinct = false;
        }
        if (same_num && distinct) return true;
    }
    bool same_col = true;  // run: one color, distinct numbers, jokers fill gaps
    for (int i = 1; i < known; i++)
        if (cols[i] != cols[0]) same_col = false;
    if (!same_col) return false;
    std::sort(nums.begin(), nums.end());
    for (int i = 1; i < known; i++)
        if (nums[i] == nums[i - 1]) return false;
    int span = known ? (nums.back() - nums.front() + 1) : 1;
    return (span - known) <= jokers;
}

int main() {
    json in;
    std::cin >> in;  // the whole turn is one JSON document

    std::vector<std::string> hand = in["hand"].get<std::vector<std::string>>();
    bool melded = in.value("you_melded", false);
    int min_meld = in["rules"]["initial_meld_minimum"];

    // Find a legal set: try every 3- then 4-tile combination.
    bool found = false;
    std::vector<std::string> chosen;
    for (int size = 3; size <= 4 && !found; size++) {
        if ((int)hand.size() < size) break;
        std::vector<int> combo(size);
        for (int i = 0; i < size; i++) combo[i] = i;
        for (;;) {
            std::vector<std::string> cand;
            int sum = 0;
            for (int i : combo) { cand.push_back(hand[i]); sum += tile_value(hand[i]); }
            if (is_valid_set(cand) && (melded || sum >= min_meld)) {
                chosen = cand;
                found = true;
                break;
            }
            int i = size - 1;  // next combination (odometer)
            while (i >= 0 && combo[i] == (int)hand.size() - size + i) i--;
            if (i < 0) break;
            combo[i]++;
            for (int j = i + 1; j < size; j++) combo[j] = combo[j - 1] + 1;
        }
    }

    json out;
    if (!found) {
        out = {{"draw", true}};
    } else {
        json nb = in["board"];
        nb.push_back(chosen);
        std::vector<std::string> remaining = hand;
        for (const auto &t : chosen) {  // remove played tiles (multiset)
            auto it = std::find(remaining.begin(), remaining.end(), t);
            if (it != remaining.end()) remaining.erase(it);
        }
        out = {{"board", nb}, {"hand", remaining}};
    }
    std::cout << out.dump() << std::endl;  // exactly one JSON document on stdout
    return 0;
}
