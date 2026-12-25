/*
 * Clere — PocketBook InkPad Color 3 (Kaleido 3) InkView Starter
 * Status: UNTESTED COMMUNITY SCAFFOLD
 *
 * Fetches full-color PNGs from /api/devices/<DEVICE_ID>/render.png and updates
 * the Kaleido 3 display using staggered 4x4 non-overlapping PartialUpdate() tiles.
 *
 * Build with PocketBook InkView SDK:
 *   arm-obreey-linux-gnueabi-gcc pocketbook_dashboard.c -o dashboard_studio.app -linkview
 */

#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include "inkview.h"

#define SERVER_BASE "http://192.168.1.100:8087"
#define DEVICE_ID   "dev-pocketbook"
#define TMP_PNG     "/tmp/dashboard_pb.png"
#define POLL_MS     60000

static void draw_diagonal_transition(ibitmap *bmp) {
    int sw = ScreenWidth();
    int sh = ScreenHeight();
    DrawBitmap(0, 0, bmp);

    /* 4x4 diagonal wave using non-overlapping PartialUpdate rects */
    int xs[5], ys[5];
    for (int i = 0; i <= 4; i++) {
        xs[i] = (i * sw) / 4;
        ys[i] = (i * sh) / 4;
    }
    for (int d = 0; d <= 6; d++) {
        for (int r = 0; r < 4; r++) {
            int c = d - r;
            if (c < 0 || c >= 4) continue;
            PartialUpdate(xs[c], ys[r], xs[c + 1] - xs[c], ys[r + 1] - ys[r]);
        }
        usleep(85000);
    }
}

static void refresh_dashboard(void) {
    char cmd[512];
    snprintf(cmd, sizeof(cmd),
             "wget -q -T 15 -O %s \"%s/api/devices/%s/render.png\"",
             TMP_PNG, SERVER_BASE, DEVICE_ID);
    if (system(cmd) == 0) {
        ibitmap *bmp = LoadPNG(TMP_PNG, 1);
        if (bmp) {
            draw_diagonal_transition(bmp);
            free(bmp);
        }
    }
    SetHardTimer("dash_poll", refresh_dashboard, POLL_MS);
}

static int main_handler(int type, int par1, int par2) {
    (void)par1;
    (void)par2;
    if (type == EVT_INIT) {
        refresh_dashboard();
    } else if (type == EVT_KEYPRESS && par1 == IV_KEY_BACK) {
        CloseApp();
    }
    return 0;
}

int main(void) {
    InkViewMain(main_handler);
    return 0;
}
