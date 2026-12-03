/*
 * Minimal Rummikub player in C (per-turn mode): parse the JSON turn, always
 * draw. Just the I/O skeleton — replace the reply with your own strategy.
 * Uses the vendored cJSON library (MIT license, see vendor/cJSON.h).
 * See docs/PROTOCOL.md for the full protocol.
 */
#include <stdio.h>
#include <stdlib.h>

#include "vendor/cJSON.h"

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

    /* 2. Parse it. turn["hand"], turn["board"], turn["you_melded"], ... —
     *    your algorithm reads the turn here. Debug output goes to stderr. */
    cJSON *turn = cJSON_Parse(buf);
    if (turn) {
        cJSON *hand = cJSON_GetObjectItem(turn, "hand");
        fprintf(stderr, "hand has %d tiles\n", cJSON_GetArraySize(hand));
    }

    /* 3. Reply on stdout: exactly one JSON document. This starter always draws. */
    puts("{\"draw\": true}");
    fflush(stdout);

    cJSON_Delete(turn);
    free(buf);
    return 0;
}
