/*
 * Minimal Rummikub player in C (starter code), using the vendored cJSON
 * library (MIT license, see vendor/cJSON.h).
 *
 * Reads one JSON turn document from stdin, writes one JSON move to stdout.
 * Strategy: play the first legal 3-4 tile set found in hand (respecting the
 * initial-meld minimum), otherwise draw. Replace the search with your own
 * algorithm.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "vendor/cJSON.h"

static int is_joker(const char *t) { return strcmp(t, "JOKER") == 0; }
static int tile_number(const char *t) { return is_joker(t) ? 0 : atoi(t); } /* atoi stops at the color letter */
static char tile_color(const char *t) { return t[strlen(t) - 1]; }
static int tile_value(const char *t) { return is_joker(t) ? 30 : tile_number(t); }

/* A legal run (same color, consecutive numbers, 3-13) or group (same number,
 * 3-4 distinct colors); jokers are wild. */
static int is_valid_set(char **ts, int n) {
    if (n < 3 || n > 13) return 0;
    int jokers = 0, known = 0, nums[16];
    char cols[16];
    for (int i = 0; i < n; i++) {
        if (is_joker(ts[i])) { jokers++; continue; }
        nums[known] = tile_number(ts[i]);
        cols[known] = tile_color(ts[i]);
        known++;
    }
    /* group: one number, all distinct colors, at most 4 tiles */
    int same_num = 1, distinct_cols = 1;
    for (int i = 1; i < known; i++) {
        if (nums[i] != nums[0]) same_num = 0;
        for (int j = 0; j < i; j++)
            if (cols[i] == cols[j]) distinct_cols = 0;
    }
    if (known > 0 && same_num && distinct_cols && n <= 4) return 1;
    /* run: one color, distinct numbers, jokers must fill every gap */
    int same_col = 1;
    for (int i = 1; i < known; i++)
        if (cols[i] != cols[0]) same_col = 0;
    if (!same_col || n > 13) return 0;
    int lo = 14, hi = 0;
    for (int i = 0; i < known; i++) {
        if (nums[i] < lo) lo = nums[i];
        if (nums[i] > hi) hi = nums[i];
        for (int j = 0; j < i; j++)
            if (nums[i] == nums[j]) return 0; /* duplicate number */
    }
    int span = known ? (hi - lo + 1) : 1;
    return (span - known) <= jokers;
}

int main(void) {
    /* 1. Read ALL of stdin until EOF — the turn is one JSON document. */
    size_t cap = 1 << 16, len = 0, r;
    char *buf = malloc(cap);
    if (!buf) return 1;
    while ((r = fread(buf + len, 1, cap - len - 1, stdin)) > 0) {
        len += r;
        if (cap - len - 1 == 0) {
            cap *= 2;
            buf = realloc(buf, cap);
            if (!buf) return 1;
        }
    }
    buf[len] = '\0';

    cJSON *doc = cJSON_Parse(buf);
    if (!doc) { /* unparseable input: the safest legal answer is to draw */
        puts("{\"draw\": true}");
        return 0;
    }

    cJSON *hand = cJSON_GetObjectItem(doc, "hand");
    cJSON *board = cJSON_GetObjectItem(doc, "board");
    int melded = cJSON_IsTrue(cJSON_GetObjectItem(doc, "you_melded"));
    int min_meld = 30;
    cJSON *mm = cJSON_GetObjectItem(cJSON_GetObjectItem(doc, "rules"), "initial_meld_minimum");
    if (cJSON_IsNumber(mm)) min_meld = mm->valueint;

    int n = cJSON_GetArraySize(hand);
    char **tiles = malloc(sizeof(char *) * (n > 0 ? n : 1));
    for (int i = 0; i < n; i++)
        tiles[i] = cJSON_GetArrayItem(hand, i)->valuestring;

    /* 2. Find a legal set to play: try every 3- then 4-tile combination. */
    int found = 0, setn = 0, used[4] = {-1, -1, -1, -1};
    char *chosen[4] = {0};
    for (int size = 3; size <= 4 && !found; size++) {
        if (n < size) break;
        int comb[4];
        for (int i = 0; i < size; i++) comb[i] = i;
        for (;;) {
            char *cand[4];
            int sum = 0;
            for (int i = 0; i < size; i++) {
                cand[i] = tiles[comb[i]];
                sum += tile_value(tiles[comb[i]]);
            }
            if (is_valid_set(cand, size) && (melded || sum >= min_meld)) {
                for (int i = 0; i < size; i++) { chosen[i] = cand[i]; used[i] = comb[i]; }
                setn = size;
                found = 1;
                break;
            }
            int i = size - 1; /* next combination (odometer) */
            while (i >= 0 && comb[i] == n - size + i) i--;
            if (i < 0) break;
            comb[i]++;
            for (int j = i + 1; j < size; j++) comb[j] = comb[j - 1] + 1;
        }
    }

    /* 3. Emit exactly one JSON document on stdout (diagnostics go to stderr). */
    cJSON *out = cJSON_CreateObject();
    if (!found) {
        cJSON_AddItemToObject(out, "draw", cJSON_CreateTrue());
    } else {
        cJSON *nb = cJSON_Duplicate(board, 1);
        cJSON *nset = cJSON_CreateArray();
        for (int i = 0; i < setn; i++)
            cJSON_AddItemToArray(nset, cJSON_CreateString(chosen[i]));
        cJSON_AddItemToArray(nb, nset);
        int *is_used = calloc(n > 0 ? n : 1, sizeof(int));
        for (int i = 0; i < setn; i++) is_used[used[i]] = 1;
        cJSON *nh = cJSON_CreateArray();
        for (int i = 0; i < n; i++)
            if (!is_used[i]) cJSON_AddItemToArray(nh, cJSON_CreateString(tiles[i]));
        free(is_used);
        cJSON_AddItemToObject(out, "board", nb);
        cJSON_AddItemToObject(out, "hand", nh);
    }
    char *s = cJSON_PrintUnformatted(out);
    if (s) {
        puts(s);        /* one line + newline; trailing whitespace is fine */
        fflush(stdout); /* make sure output leaves before we exit */
        free(s);
    }
    cJSON_Delete(out);
    cJSON_Delete(doc);
    free(tiles);
    free(buf);
    return 0;
}
