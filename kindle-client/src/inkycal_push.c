/*
 * inkycal_push.c - Real-time dirty-rect push & /dev/fb0 blitter for Kindle PW1 (EY21)
 *
 * Connects over plain HTTP to appserver:8086/action/stream, receives INKY-framed
 * zlib-compressed dirty-rect grayscale updates and JSON metadata, and blits
 * directly to /dev/fb0 using Freescale i.MX50 MXCFB_SEND_UPDATE ioctls
 * (DU ~260ms, GL16 ~450ms, GC16 ~900ms) with automatic fallback to eips -g.
 *
 * Exit code 42 signals start_dashboard.sh to enter Stage 2 Critical Battery Save.
 */

#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/fb.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>
#include <zlib.h>

/* --- INKY binary wire protocol (24-byte little-endian header) --- */
#define INKY_MAGIC       "INKY"
#define INKY_HEADER_SIZE 24

#define MSG_FRAME      1
#define MSG_META       2
#define MSG_KEEPALIVE  3
#define MSG_DEEP_CLEAN 4

#define WF_DU    0
#define WF_GL16  1
#define WF_GC16  2
#define WF_A2    3

#define FLAG_ZLIB        0x0001
#define FLAG_FULL_FLASH  0x0002
#define FLAG_FORCE       0x0004
#define FLAG_PAGE_CHANGE 0x0008

#define EXIT_CRITICAL_BATTERY 42

/* --- Freescale i.MX50 mxcfb ioctl definitions (Kindle PW1 / Linux 2.6.31) --- */
#define GRAYSCALE_8BIT          0x1
#define GRAYSCALE_8BIT_INVERTED 0x2

#define MXCFB_WF_INIT 0
#define MXCFB_WF_DU   1
#define MXCFB_WF_GC16 2
#define MXCFB_WF_GL16 3
#define MXCFB_WF_A2   4
#define MXCFB_WF_AUTO 257

#define UPDATE_MODE_PARTIAL 0
#define UPDATE_MODE_FULL    1
#define TEMP_USE_AMBIENT    0x1000

struct mxcfb_rect {
    uint32_t top;
    uint32_t left;
    uint32_t width;
    uint32_t height;
};

struct mxcfb_alt_buffer_data {
    uint32_t phys_addr;
    uint32_t width;
    uint32_t height;
    struct mxcfb_rect alt_update_region;
};

struct mxcfb_alt_buffer_data_k5 {
    uint32_t virt_addr;
    uint32_t phys_addr;
    uint32_t width;
    uint32_t height;
    struct mxcfb_rect alt_update_region;
};

/* Lab126 Kindle PW1 (5.3.x - 5.6.x): 72 bytes (0x4048462E) */
struct mxcfb_update_data_k5_72 {
    struct mxcfb_rect update_region;
    uint32_t waveform_mode;
    uint32_t update_mode;
    uint32_t update_marker;
    uint32_t hist_bw_waveform_mode;
    uint32_t hist_gray_waveform_mode;
    int temp;
    unsigned int flags;
    struct mxcfb_alt_buffer_data alt_buffer_data;
};

/* Lab126 Kindle K5 / PW1 variant without hist_* fields: 68 bytes (0x4044462E) */
struct mxcfb_update_data_k5_68 {
    struct mxcfb_rect update_region;
    uint32_t waveform_mode;
    uint32_t update_mode;
    uint32_t update_marker;
    int temp;
    unsigned int flags;
    struct mxcfb_alt_buffer_data_k5 alt_buffer_data;
};

/* Standard Freescale i.MX50 struct: 64 bytes (0x4040462E) */
struct mxcfb_update_data_std64 {
    struct mxcfb_rect update_region;
    uint32_t waveform_mode;
    uint32_t update_mode;
    uint32_t update_marker;
    int temp;
    unsigned int flags;
    struct mxcfb_alt_buffer_data alt_buffer_data;
};

#define MXCFB_SEND_UPDATE_K5_72  _IOW('F', 0x2E, struct mxcfb_update_data_k5_72)
#define MXCFB_SEND_UPDATE_K5_68  _IOW('F', 0x2E, struct mxcfb_update_data_k5_68)
#define MXCFB_SEND_UPDATE_STD64  _IOW('F', 0x2E, struct mxcfb_update_data_std64)

/* --- Globals --- */
static volatile sig_atomic_t g_stop = 0;

static void on_signal(int sig) {
    (void)sig;
    g_stop = 1;
}

static void log_msg(const char *fmt, ...) {
    time_t now = time(NULL);
    struct tm tm_now;
    char ts[32];
    localtime_r(&now, &tm_now);
    strftime(ts, sizeof(ts), "%Y-%m-%d %H:%M:%S", &tm_now);
    fprintf(stdout, "[%s] [push] ", ts);
    va_list ap;
    va_start(ap, fmt);
    vfprintf(stdout, fmt, ap);
    va_end(ap);
    fputc('\n', stdout);
    fflush(stdout);
}

static uint16_t rd_u16_le(const uint8_t *p) {
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}

static uint32_t rd_u32_le(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

/* --- Framebuffer handle --- */
typedef struct {
    int fd;
    uint8_t *map;
    size_t map_len;
    uint32_t xres;
    uint32_t yres;
    uint32_t line_length;
    uint32_t bpp;
    int invert_pixels;
    uint32_t marker;
    int ioctl_variant; /* 0=auto, 1=k5_76, 2=k5_68, 3=std64 */
    int fallback_eips;
} fb_ctx_t;

static int fb_init(fb_ctx_t *fb, int invert_override) {
    memset(fb, 0, sizeof(*fb));
    fb->fd = -1;
    fb->marker = 1;

    fb->fd = open("/dev/fb0", O_RDWR);
    if (fb->fd < 0) {
        log_msg("WARN: open(/dev/fb0) failed: %s (using eips fallback)", strerror(errno));
        fb->fallback_eips = 1;
        return -1;
    }

    struct fb_var_screeninfo vinfo;
    struct fb_fix_screeninfo finfo;
    if (ioctl(fb->fd, FBIOGET_VSCREENINFO, &vinfo) < 0 ||
        ioctl(fb->fd, FBIOGET_FSCREENINFO, &finfo) < 0) {
        log_msg("WARN: fb ioctl info failed: %s (using eips fallback)", strerror(errno));
        close(fb->fd);
        fb->fd = -1;
        fb->fallback_eips = 1;
        return -1;
    }

    fb->xres = vinfo.xres;
    fb->yres = vinfo.yres;
    fb->line_length = finfo.line_length;
    fb->bpp = vinfo.bits_per_pixel;
    fb->map_len = (size_t)finfo.smem_len;
    if (fb->map_len < (size_t)fb->line_length * fb->yres) {
        fb->map_len = (size_t)fb->line_length * fb->yres;
    }

    if (invert_override >= 0) {
        fb->invert_pixels = invert_override;
    } else {
        fb->invert_pixels = (vinfo.grayscale == GRAYSCALE_8BIT_INVERTED) ? 1 : 0;
    }

    if (fb->bpp != 8) {
        log_msg("WARN: unexpected fb bpp=%u (expected 8); using eips fallback", fb->bpp);
        close(fb->fd);
        fb->fd = -1;
        fb->fallback_eips = 1;
        return -1;
    }

    fb->map = mmap(NULL, fb->map_len, PROT_READ | PROT_WRITE, MAP_SHARED, fb->fd, 0);
    if (fb->map == MAP_FAILED) {
        log_msg("WARN: mmap(/dev/fb0) failed: %s (using eips fallback)", strerror(errno));
        fb->map = NULL;
        close(fb->fd);
        fb->fd = -1;
        fb->fallback_eips = 1;
        return -1;
    }

    log_msg("fb0 ready: %ux%u stride=%u bpp=%u grayscale=%u invert=%d",
            fb->xres, fb->yres, fb->line_length, fb->bpp, vinfo.grayscale, fb->invert_pixels);
    return 0;
}

static void fb_close(fb_ctx_t *fb) {
    if (fb->map) {
        munmap(fb->map, fb->map_len);
        fb->map = NULL;
    }
    if (fb->fd >= 0) {
        close(fb->fd);
        fb->fd = -1;
    }
}

static uint32_t map_waveform(uint8_t wf) {
    switch (wf) {
        case WF_DU:   return MXCFB_WF_DU;
        case WF_GL16: return MXCFB_WF_GL16;
        case WF_GC16: return MXCFB_WF_GC16;
        case WF_A2:   return MXCFB_WF_A2;
        default:      return MXCFB_WF_GL16;
    }
}

static int send_mxcfb_update(fb_ctx_t *fb, uint32_t x, uint32_t y, uint32_t w, uint32_t h,
                             uint32_t wf_mode, uint32_t upd_mode) {
    uint32_t marker = fb->marker++;
    if (fb->marker == 0) fb->marker = 1;

    /* Try variants in order if not yet locked: K5_72 (Kindle PW1 5.6.x = 0x4048462E), K5_68, STD64 */
    int order[3] = {1, 2, 3};
    int count = 3;
    if (fb->ioctl_variant >= 1 && fb->ioctl_variant <= 3) {
        order[0] = fb->ioctl_variant;
        count = 1;
    }

    int last_err = EINVAL;
    for (int i = 0; i < count; i++) {
        int v = order[i];
        int rc = -1;
        if (v == 1) {
            struct mxcfb_update_data_k5_72 u;
            memset(&u, 0, sizeof(u));
            u.update_region.top = y;
            u.update_region.left = x;
            u.update_region.width = w;
            u.update_region.height = h;
            u.waveform_mode = wf_mode;
            u.update_mode = upd_mode;
            u.update_marker = marker;
            u.hist_bw_waveform_mode = 0;
            u.hist_gray_waveform_mode = 0;
            u.temp = TEMP_USE_AMBIENT;
            u.flags = 0;
            rc = ioctl(fb->fd, MXCFB_SEND_UPDATE_K5_72, &u);
        } else if (v == 2) {
            struct mxcfb_update_data_k5_68 u;
            memset(&u, 0, sizeof(u));
            u.update_region.top = y;
            u.update_region.left = x;
            u.update_region.width = w;
            u.update_region.height = h;
            u.waveform_mode = wf_mode;
            u.update_mode = upd_mode;
            u.update_marker = marker;
            u.temp = TEMP_USE_AMBIENT;
            u.flags = 0;
            rc = ioctl(fb->fd, MXCFB_SEND_UPDATE_K5_68, &u);
        } else {
            struct mxcfb_update_data_std64 u;
            memset(&u, 0, sizeof(u));
            u.update_region.top = y;
            u.update_region.left = x;
            u.update_region.width = w;
            u.update_region.height = h;
            u.waveform_mode = wf_mode;
            u.update_mode = upd_mode;
            u.update_marker = marker;
            u.temp = TEMP_USE_AMBIENT;
            u.flags = 0;
            rc = ioctl(fb->fd, MXCFB_SEND_UPDATE_STD64, &u);
        }
        if (rc == 0) {
            if (fb->ioctl_variant == 0) {
                fb->ioctl_variant = v;
                log_msg("mxcfb ioctl locked to variant=%d (%s)",
                        v, v == 1 ? "k5_72" : (v == 2 ? "k5_68" : "std64"));
            }
            return 0;
        }
        last_err = errno;
    }
    errno = last_err;
    return -1;
}

static int fb_blit_rect(fb_ctx_t *fb, uint16_t x, uint16_t y, uint16_t w, uint16_t h,
                        const uint8_t *gray, uint8_t wf, uint16_t flags) {
    if (fb->fallback_eips || !fb->map || fb->fd < 0) {
        return -1;
    }
    if (x >= fb->xres || y >= fb->yres || w == 0 || h == 0) {
        return 0;
    }
    uint32_t cw = w;
    uint32_t ch = h;
    if ((uint32_t)x + cw > fb->xres) cw = fb->xres - x;
    if ((uint32_t)y + ch > fb->yres) ch = fb->yres - y;

    for (uint32_t row = 0; row < ch; row++) {
        uint8_t *dst = fb->map + ((size_t)(y + row) * fb->line_length) + x;
        const uint8_t *src = gray + ((size_t)row * w);
        if (fb->invert_pixels) {
            for (uint32_t col = 0; col < cw; col++) {
                dst[col] = (uint8_t)(255 - src[col]);
            }
        } else {
            memcpy(dst, src, cw);
        }
    }

    uint32_t wf_mode = map_waveform(wf);
    uint32_t upd_mode = (flags & FLAG_FULL_FLASH) ? UPDATE_MODE_FULL : UPDATE_MODE_PARTIAL;
    if (send_mxcfb_update(fb, x, y, cw, ch, wf_mode, upd_mode) < 0) {
        log_msg("WARN: MXCFB_SEND_UPDATE failed: %s (switching to eips fallback)", strerror(errno));
        fb->fallback_eips = 1;
        return -1;
    }
    return 0;
}

static int fb_blit_subrect_from_full(fb_ctx_t *fb, const uint8_t *full_gray, uint32_t full_w,
                                     uint32_t sx, uint32_t sy, uint32_t sw, uint32_t sh,
                                     uint32_t wf_mode) {
    if (fb->fallback_eips || !fb->map || fb->fd < 0) return -1;
    if (sx >= fb->xres || sy >= fb->yres || sw == 0 || sh == 0) return 0;
    if (sx + sw > fb->xres) sw = fb->xres - sx;
    if (sy + sh > fb->yres) sh = fb->yres - sy;

    for (uint32_t row = 0; row < sh; row++) {
        uint8_t *dst = fb->map + ((size_t)(sy + row) * fb->line_length) + sx;
        const uint8_t *src = full_gray + ((size_t)(sy + row) * full_w) + sx;
        if (fb->invert_pixels) {
            for (uint32_t col = 0; col < sw; col++) {
                dst[col] = (uint8_t)(255 - src[col]);
            }
        } else {
            memcpy(dst, src, sw);
        }
    }
    if (send_mxcfb_update(fb, sx, sy, sw, sh, wf_mode, UPDATE_MODE_PARTIAL) < 0) {
        log_msg("WARN: transition MXCFB_SEND_UPDATE failed: %s", strerror(errno));
        fb->fallback_eips = 1;
        return -1;
    }
    return 0;
}

static int fb_blit_transition(fb_ctx_t *fb, const uint8_t *gray, uint32_t w, uint32_t h,
                              uint8_t wf, uint16_t flags, const char *transition,
                              const char *orientation, uint32_t seq) {
    if (fb->fallback_eips || !fb->map || fb->fd < 0) return -1;
    uint32_t cw = (w > fb->xres) ? fb->xres : w;
    uint32_t ch = (h > fb->yres) ? fb->yres : h;
    uint32_t wf_mode = (flags & FLAG_FULL_FLASH) ? MXCFB_WF_GC16 : map_waveform(wf);

    static const char *RANDOM_MODES[8] = {
        "sweep_lr", "sweep_tb", "diagonal", "mosaic",
        "checkerboard", "ripple", "spiral", "curtain"
    };
    const char *mode = transition;
    if (!mode || !mode[0] || strcmp(mode, "instant") == 0) {
        return fb_blit_rect(fb, 0, 0, (uint16_t)w, (uint16_t)h, gray, wf, flags);
    }
    if (strcmp(mode, "random") == 0) {
        uint32_t pick = (uint32_t)(time(NULL) ^ (seq * 2654435761u)) % 8u;
        mode = RANDOM_MODES[pick];
    }

    int is_land = (orientation && (strcmp(orientation, "landscape_cw") == 0 ||
                                   strcmp(orientation, "landscape_ccw") == 0));

    /* Band-based sweeps (10 non-overlapping bands; orientation-aware) */
    if (strcmp(mode, "sweep_lr") == 0 || strcmp(mode, "sweep_tb") == 0 || strcmp(mode, "curtain") == 0) {
        int horiz_bands = (strcmp(mode, "sweep_tb") == 0) ? (is_land ? 0 : 1) : (is_land ? 1 : 0);
        const int N = 10;
        uint32_t edges[11];
        uint32_t total = horiz_bands ? ch : cw;
        for (int i = 0; i <= N; i++) {
            edges[i] = (uint32_t)((i * (uint64_t)total) / (uint64_t)N);
        }
        if (strcmp(mode, "curtain") == 0) {
            for (int step = 0; step < N / 2; step++) {
                int a = (N / 2 - 1) - step;
                int b = (N / 2) + step;
                int pair[2] = {a, b};
                for (int p = 0; p < 2; p++) {
                    int k = pair[p];
                    uint32_t s = edges[k], sz = edges[k + 1] - edges[k];
                    int rc = horiz_bands
                        ? fb_blit_subrect_from_full(fb, gray, w, 0, s, cw, sz, wf_mode)
                        : fb_blit_subrect_from_full(fb, gray, w, s, 0, sz, ch, wf_mode);
                    if (rc < 0) return -1;
                }
                if (step + 1 < N / 2) usleep(75000);
            }
        } else {
            for (int i = 0; i < N; i++) {
                uint32_t s = edges[i], sz = edges[i + 1] - edges[i];
                int rc = horiz_bands
                    ? fb_blit_subrect_from_full(fb, gray, w, 0, s, cw, sz, wf_mode)
                    : fb_blit_subrect_from_full(fb, gray, w, s, 0, sz, ch, wf_mode);
                if (rc < 0) return -1;
                if (i + 1 < N) usleep(55000);
            }
        }
        return 0;
    }

    /* 16 Uniform Blocks (4x4 grid = exact 1:1 fit for i.MX50's 16 concurrent hardware LUTs) */
    uint32_t xs[5], ys[5];
    for (int i = 0; i <= 4; i++) {
        xs[i] = (uint32_t)((i * (uint64_t)cw) / 4u);
        ys[i] = (uint32_t)((i * (uint64_t)ch) / 4u);
    }

    if (strcmp(mode, "diagonal") == 0) {
        for (int d = 0; d <= 6; d++) {
            for (int r = 0; r < 4; r++) {
                int c = d - r;
                if (c < 0 || c >= 4) continue;
                if (fb_blit_subrect_from_full(fb, gray, w, xs[c], ys[r], xs[c + 1] - xs[c], ys[r + 1] - ys[r], wf_mode) < 0) {
                    return -1;
                }
            }
            if (d < 6) usleep(75000);
        }
        return 0;
    }

    if (strcmp(mode, "checkerboard") == 0) {
        for (int parity = 0; parity < 2; parity++) {
            for (int r = 0; r < 4; r++) {
                for (int c = 0; c < 4; c++) {
                    if (((r + c) & 1) != parity) continue;
                    if (fb_blit_subrect_from_full(fb, gray, w, xs[c], ys[r], xs[c + 1] - xs[c], ys[r + 1] - ys[r], wf_mode) < 0) {
                        return -1;
                    }
                }
            }
            if (parity == 0) usleep(180000);
        }
        return 0;
    }

    if (strcmp(mode, "ripple") == 0) {
        static const int RINGS[16] = {
            2, 1, 1, 2,
            1, 0, 0, 1,
            1, 0, 0, 1,
            2, 1, 1, 2
        };
        for (int ring = 0; ring <= 2; ring++) {
            for (int i = 0; i < 16; i++) {
                if (RINGS[i] != ring) continue;
                int r = i / 4, c = i % 4;
                if (fb_blit_subrect_from_full(fb, gray, w, xs[c], ys[r], xs[c + 1] - xs[c], ys[r + 1] - ys[r], wf_mode) < 0) {
                    return -1;
                }
            }
            if (ring < 2) usleep(120000);
        }
        return 0;
    }

    if (strcmp(mode, "spiral") == 0) {
        static const int SPIRAL_ORDER[16] = {
            0, 1, 2, 3, 7, 11, 15, 14, 13, 12, 8, 4, 5, 6, 10, 9
        };
        for (int i = 0; i < 16; i++) {
            int idx = SPIRAL_ORDER[i];
            int r = idx / 4, c = idx % 4;
            if (fb_blit_subrect_from_full(fb, gray, w, xs[c], ys[r], xs[c + 1] - xs[c], ys[r + 1] - ys[r], wf_mode) < 0) {
                return -1;
            }
            if (i + 1 < 16) usleep(45000);
        }
        return 0;
    }

    if (strcmp(mode, "mosaic") == 0) {
        int order[16];
        for (int i = 0; i < 16; i++) order[i] = i;
        uint32_t rng = (uint32_t)(time(NULL) ^ (seq * 1103515245u) ^ 0x9e3779b9u);
        for (int i = 15; i > 0; i--) {
            rng = rng * 1664525u + 1013904223u;
            int j = (int)(rng % (uint32_t)(i + 1));
            int tmp = order[i];
            order[i] = order[j];
            order[j] = tmp;
        }
        for (int i = 0; i < 16; i++) {
            int idx = order[i];
            int r = idx / 4, c = idx % 4;
            if (fb_blit_subrect_from_full(fb, gray, w, xs[c], ys[r], xs[c + 1] - xs[c], ys[r + 1] - ys[r], wf_mode) < 0) {
                return -1;
            }
            if (i + 1 < 16) usleep(48000);
        }
        return 0;
    }

    return fb_blit_rect(fb, 0, 0, (uint16_t)w, (uint16_t)h, gray, wf, flags);
}

/* --- Runtime state extracted from META --- */
typedef struct {
    char hash[80];
    char orientation[24];
    char page_transition[32];
    int has_clock;
    int has_weather;
    int has_status_bar;
    int fl_intensity;
    int fl_timeout_seconds;
    int fl_always_on_usb;
    int critical_battery;
} meta_state_t;

static int read_file_trim(const char *path, char *buf, size_t cap) {
    FILE *f = fopen(path, "r");
    if (!f) return -1;
    size_t n = fread(buf, 1, cap - 1, f);
    fclose(f);
    buf[n] = '\0';
    while (n > 0 && (buf[n - 1] == '\n' || buf[n - 1] == '\r' || buf[n - 1] == ' ' || buf[n - 1] == '\t')) {
        buf[--n] = '\0';
    }
    return 0;
}

static int json_get_bool(const char *json, const char *key, int def_val) {
    char pat[96];
    snprintf(pat, sizeof(pat), "\"%s\"", key);
    const char *p = strstr(json, pat);
    if (!p) return def_val;
    p = strchr(p + strlen(pat), ':');
    if (!p) return def_val;
    p++;
    while (*p == ' ' || *p == '\t') p++;
    if (strncmp(p, "true", 4) == 0) return 1;
    if (strncmp(p, "false", 5) == 0) return 0;
    return def_val;
}

static int json_get_int(const char *json, const char *key, int def_val) {
    char pat[96];
    snprintf(pat, sizeof(pat), "\"%s\"", key);
    const char *p = strstr(json, pat);
    if (!p) return def_val;
    p = strchr(p + strlen(pat), ':');
    if (!p) return def_val;
    p++;
    while (*p == ' ' || *p == '\t') p++;
    char *end = NULL;
    long v = strtol(p, &end, 10);
    if (end == p) return def_val;
    return (int)v;
}

static int json_get_str(const char *json, const char *key, char *out, size_t cap) {
    char pat[96];
    snprintf(pat, sizeof(pat), "\"%s\"", key);
    const char *p = strstr(json, pat);
    if (!p) return -1;
    p = strchr(p + strlen(pat), ':');
    if (!p) return -1;
    p++;
    while (*p == ' ' || *p == '\t') p++;
    if (*p != '"') return -1;
    p++;
    size_t i = 0;
    while (*p && *p != '"' && i + 1 < cap) {
        out[i++] = *p++;
    }
    out[i] = '\0';
    return 0;
}

static int is_usb_charging(void) {
    FILE *p = popen("lipc-get-prop com.lab126.powerd isCharging 2>/dev/null", "r");
    if (!p) return 0;
    char buf[32] = {0};
    if (fgets(buf, sizeof(buf), p) == NULL) buf[0] = '\0';
    pclose(p);
    return strchr(buf, '1') != NULL;
}

static void apply_frontlight_policy(const meta_state_t *st) {
    char sb[64] = {0};
    if (read_file_trim("/tmp/inkycal_standby", sb, sizeof(sb)) == 0) {
        unlink("/tmp/inkycal_fl_timer_id");
        (void)system("sh /mnt/us/dashboard/set_frontlight.sh 0 >/dev/null 2>&1");
        return;
    }
    if (st->fl_intensity < 0) return;

    int usb_on = st->fl_always_on_usb && is_usb_charging();
    if (st->fl_timeout_seconds > 0 && !usb_on) {
        struct stat st_buf;
        if (stat("/tmp/inkycal_fl_timer_id", &st_buf) != 0) {
            (void)system("sh /mnt/us/dashboard/set_frontlight.sh 0 >/dev/null 2>&1");
        }
    } else {
        unlink("/tmp/inkycal_fl_timer_id");
        char cmd[128];
        snprintf(cmd, sizeof(cmd), "sh /mnt/us/dashboard/set_frontlight.sh %d >/dev/null 2>&1", st->fl_intensity);
        (void)system(cmd);
    }
}

static int handle_meta(meta_state_t *st, const uint8_t *payload, uint32_t len) {
    char *json = malloc(len + 1);
    if (!json) return 0;
    memcpy(json, payload, len);
    json[len] = '\0';

    /* Atomically write /tmp/inkycal_meta.json and /tmp/meta.json */
    FILE *f = fopen("/tmp/inkycal_meta.json.tmp", "wb");
    if (f) {
        fwrite(json, 1, len, f);
        fputc('\n', f);
        fclose(f);
        rename("/tmp/inkycal_meta.json.tmp", "/tmp/inkycal_meta.json");
    }
    FILE *f2 = fopen("/tmp/meta.json.tmp", "wb");
    if (f2) {
        fwrite(json, 1, len, f2);
        fputc('\n', f2);
        fclose(f2);
        rename("/tmp/meta.json.tmp", "/tmp/meta.json");
    }

    char hbuf[80] = {0};
    if (json_get_str(json, "hash", hbuf, sizeof(hbuf)) == 0 && hbuf[0]) {
        strncpy(st->hash, hbuf, sizeof(st->hash) - 1);
        FILE *hf = fopen("/tmp/inkycal.hash", "wb");
        if (hf) {
            fprintf(hf, "%s\n", st->hash);
            fclose(hf);
        }
    }

    st->has_clock = json_get_bool(json, "has_clock", 0);
    st->has_weather = json_get_bool(json, "has_weather", 0);
    st->has_status_bar = json_get_bool(json, "has_status_bar", 0);
    st->fl_intensity = json_get_int(json, "fl_intensity", -1);
    st->fl_timeout_seconds = json_get_int(json, "fl_timeout_seconds", 0);
    st->fl_always_on_usb = json_get_bool(json, "fl_always_on_usb", 0);

    char obuf[24] = {0};
    if (json_get_str(json, "orientation", obuf, sizeof(obuf)) == 0 && obuf[0]) {
        strncpy(st->orientation, obuf, sizeof(st->orientation) - 1);
    }
    char tbuf[32] = {0};
    if (json_get_str(json, "page_transition", tbuf, sizeof(tbuf)) == 0 && tbuf[0]) {
        strncpy(st->page_transition, tbuf, sizeof(st->page_transition) - 1);
    }

    char stage[32] = {0};
    st->critical_battery = (json_get_str(json, "battery_save_stage", stage, sizeof(stage)) == 0 &&
                            strcmp(stage, "critical") == 0);

    free(json);
    apply_frontlight_policy(st);
    return st->critical_battery ? EXIT_CRITICAL_BATTERY : 0;
}

static int standby_allows_frame(const meta_state_t *st, uint16_t flags) {
    char sb[64] = {0};
    if (read_file_trim("/tmp/inkycal_standby", sb, sizeof(sb)) != 0) {
        return 1; /* not in standby */
    }
    if (flags & FLAG_FORCE) return 1;
    if (strcmp(sb, "blank_white") == 0) return 0;
    if (strcmp(sb, "fl_only") == 0) return 1;
    /* keep / page standby: only allow clock, weather, or status bar updates */
    return (st->has_clock || st->has_weather || st->has_status_bar);
}

/* --- Buffered HTTP/chunked reader --- */
typedef struct {
    int fd;
    int chunked;
    size_t chunk_rem;
    uint8_t buf[16384];
    size_t pos;
    size_t len;
} http_reader_t;

static int raw_refill(http_reader_t *r) {
    r->pos = 0;
    r->len = 0;
    while (!g_stop) {
        ssize_t n = recv(r->fd, r->buf, sizeof(r->buf), 0);
        if (n > 0) {
            r->len = (size_t)n;
            return 0;
        }
        if (n == 0) return -1;
        if (errno == EINTR) continue;
        return -1;
    }
    return -1;
}

static int raw_read_byte(http_reader_t *r, uint8_t *out) {
    if (r->pos >= r->len) {
        if (raw_refill(r) < 0) return -1;
    }
    *out = r->buf[r->pos++];
    return 0;
}

static int raw_read_line(http_reader_t *r, char *line, size_t cap) {
    size_t i = 0;
    while (i + 1 < cap) {
        uint8_t c;
        if (raw_read_byte(r, &c) < 0) return -1;
        if (c == '\n') {
            if (i > 0 && line[i - 1] == '\r') i--;
            line[i] = '\0';
            return (int)i;
        }
        line[i++] = (char)c;
    }
    line[i] = '\0';
    return (int)i;
}

static int raw_read_exact(http_reader_t *r, uint8_t *dst, size_t n) {
    size_t got = 0;
    while (got < n) {
        if (r->pos < r->len) {
            size_t avail = r->len - r->pos;
            size_t take = (n - got < avail) ? (n - got) : avail;
            memcpy(dst + got, r->buf + r->pos, take);
            r->pos += take;
            got += take;
        } else {
            if (raw_refill(r) < 0) return -1;
        }
    }
    return 0;
}

static int http_read_body_exact(http_reader_t *r, uint8_t *dst, size_t n) {
    if (!r->chunked) {
        return raw_read_exact(r, dst, n);
    }
    size_t got = 0;
    while (got < n) {
        if (r->chunk_rem == 0) {
            char line[128];
            do {
                if (raw_read_line(r, line, sizeof(line)) < 0) return -1;
            } while (line[0] == '\0');
            unsigned long sz = strtoul(line, NULL, 16);
            if (sz == 0) return -1; /* EOF chunk */
            r->chunk_rem = (size_t)sz;
        }
        size_t take = (n - got < r->chunk_rem) ? (n - got) : r->chunk_rem;
        if (raw_read_exact(r, dst + got, take) < 0) return -1;
        r->chunk_rem -= take;
        got += take;
        if (r->chunk_rem == 0) {
            uint8_t crlf[2];
            if (raw_read_exact(r, crlf, 2) < 0) return -1;
        }
    }
    return 0;
}

static int connect_stream(const char *host, int port, const char *since_hash, http_reader_t *r) {
    memset(r, 0, sizeof(*r));
    r->fd = socket(AF_INET, SOCK_STREAM, 0);
    if (r->fd < 0) return -1;

    struct timeval tv;
    tv.tv_sec = 45;
    tv.tv_usec = 0;
    setsockopt(r->fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    tv.tv_sec = 10;
    setsockopt(r->fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
    int one = 1;
    setsockopt(r->fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
    setsockopt(r->fd, SOL_SOCKET, SO_KEEPALIVE, &one, sizeof(one));

    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons((uint16_t)port);
    if (inet_pton(AF_INET, host, &addr.sin_addr) != 1) {
        close(r->fd);
        r->fd = -1;
        return -1;
    }

    if (connect(r->fd, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
        close(r->fd);
        r->fd = -1;
        return -1;
    }

    char req[512];
    int req_len;
    if (since_hash && since_hash[0]) {
        req_len = snprintf(req, sizeof(req),
                           "GET /action/stream?since=%s HTTP/1.1\r\n"
                           "Host: %s:%d\r\n"
                           "Connection: keep-alive\r\n"
                           "User-Agent: inkycal-push/1.0\r\n\r\n",
                           since_hash, host, port);
    } else {
        req_len = snprintf(req, sizeof(req),
                           "GET /action/stream HTTP/1.1\r\n"
                           "Host: %s:%d\r\n"
                           "Connection: keep-alive\r\n"
                           "User-Agent: inkycal-push/1.0\r\n\r\n",
                           host, port);
    }

    ssize_t sent = 0;
    while (sent < req_len) {
        ssize_t n = send(r->fd, req + sent, (size_t)(req_len - sent), 0);
        if (n <= 0) {
            close(r->fd);
            r->fd = -1;
            return -1;
        }
        sent += n;
    }

    /* Parse HTTP status + headers */
    char line[512];
    if (raw_read_line(r, line, sizeof(line)) < 0) {
        close(r->fd);
        r->fd = -1;
        return -1;
    }
    if (strstr(line, " 200 ") == NULL) {
        log_msg("WARN: stream HTTP status: %s", line);
        close(r->fd);
        r->fd = -1;
        return -1;
    }
    while (1) {
        int l = raw_read_line(r, line, sizeof(line));
        if (l < 0) {
            close(r->fd);
            r->fd = -1;
            return -1;
        }
        if (l == 0) break;
        if (strcasestr(line, "Transfer-Encoding:") && strcasestr(line, "chunked")) {
            r->chunked = 1;
        }
    }
    return 0;
}

int main(int argc, char **argv) {
    const char *host = "192.168.1.100";
    int port = 8086;
    int invert_override = -1;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--host") == 0 && i + 1 < argc) {
            host = argv[++i];
        } else if (strcmp(argv[i], "--port") == 0 && i + 1 < argc) {
            port = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--invert") == 0) {
            invert_override = 1;
        } else if (strcmp(argv[i], "--no-invert") == 0) {
            invert_override = 0;
        }
    }

    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);
    signal(SIGPIPE, SIG_IGN);

    fb_ctx_t fb;
    fb_init(&fb, invert_override);

    meta_state_t meta;
    memset(&meta, 0, sizeof(meta));
    meta.fl_intensity = -1;
    (void)read_file_trim("/tmp/inkycal.hash", meta.hash, sizeof(meta.hash));

    size_t raw_cap = 1024 * 1024; /* 1 MB >= 758*1024 */
    uint8_t *raw_buf = malloc(raw_cap);
    size_t pay_cap = 1024 * 1024;
    uint8_t *pay_buf = malloc(pay_cap);
    if (!raw_buf || !pay_buf) {
        log_msg("ERR: out of memory");
        fb_close(&fb);
        return 1;
    }

    int backoff = 1;
    int exit_code = 0;

    while (!g_stop) {
        http_reader_t r;
        if (connect_stream(host, port, meta.hash, &r) < 0) {
            log_msg("WARN: connect %s:%d failed; retry in %ds", host, port, backoff);
            for (int s = 0; s < backoff && !g_stop; s++) sleep(1);
            backoff = (backoff < 10) ? (backoff * 2) : 10;
            if (backoff > 10) backoff = 10;
            continue;
        }

        backoff = 1;
        log_msg("Connected to http://%s:%d/action/stream (since=%.8s)", host, port, meta.hash);

        while (!g_stop) {
            uint8_t hdr[INKY_HEADER_SIZE];
            if (http_read_body_exact(&r, hdr, INKY_HEADER_SIZE) < 0) {
                log_msg("Stream closed/timed out; reconnecting...");
                break;
            }
            if (memcmp(hdr, INKY_MAGIC, 4) != 0) {
                log_msg("WARN: bad frame magic; reconnecting...");
                break;
            }

            uint8_t msg_type = hdr[4];
            uint8_t wf = hdr[5];
            uint16_t flags = rd_u16_le(hdr + 6);
            uint16_t x = rd_u16_le(hdr + 8);
            uint16_t y = rd_u16_le(hdr + 10);
            uint16_t w = rd_u16_le(hdr + 12);
            uint16_t h = rd_u16_le(hdr + 14);
            uint32_t payload_len = rd_u32_le(hdr + 16);
            uint32_t seq = rd_u32_le(hdr + 20);

            if (payload_len > 2 * 1024 * 1024) {
                log_msg("WARN: oversized payload %u; reconnecting...", payload_len);
                break;
            }
            if (payload_len > pay_cap) {
                uint8_t *nb = realloc(pay_buf, payload_len + 64);
                if (!nb) break;
                pay_buf = nb;
                pay_cap = payload_len + 64;
            }
            if (payload_len > 0) {
                if (http_read_body_exact(&r, pay_buf, payload_len) < 0) {
                    log_msg("Stream read error on payload; reconnecting...");
                    break;
                }
            }

            if (msg_type == MSG_KEEPALIVE) {
                continue;
            } else if (msg_type == MSG_META) {
                int rc = handle_meta(&meta, pay_buf, payload_len);
                if (rc == EXIT_CRITICAL_BATTERY) {
                    log_msg("Stage 2 critical battery detected; handing off to supervisor");
                    exit_code = EXIT_CRITICAL_BATTERY;
                    g_stop = 1;
                    break;
                }
            } else if (msg_type == MSG_DEEP_CLEAN) {
                (void)system("sh /mnt/us/dashboard/update_dashboard.sh deep_clean >/dev/null 2>&1");
            } else if (msg_type == MSG_FRAME) {
                if (!standby_allows_frame(&meta, flags)) {
                    continue;
                }
                size_t expected = (size_t)w * (size_t)h;
                if (expected == 0 || expected > raw_cap) {
                    log_msg("WARN: invalid frame rect %ux%u", w, h);
                    continue;
                }
                const uint8_t *gray_ptr = pay_buf;
                if (flags & FLAG_ZLIB) {
                    uLongf dest_len = (uLongf)raw_cap;
                    int zrc = uncompress(raw_buf, &dest_len, pay_buf, (uLong)payload_len);
                    if (zrc != Z_OK || dest_len != expected) {
                        log_msg("WARN: zlib uncompress failed rc=%d got=%lu exp=%zu",
                                zrc, (unsigned long)dest_len, expected);
                        continue;
                    }
                    gray_ptr = raw_buf;
                } else if (payload_len != expected) {
                    log_msg("WARN: raw payload len %u != %zu", payload_len, expected);
                    continue;
                }

                int is_trans_event = ((flags & FLAG_PAGE_CHANGE) != 0 || (flags & FLAG_FULL_FLASH) != 0);
                int use_trans = (is_trans_event && x == 0 && y == 0 &&
                                 w >= fb.xres - 4 && h >= fb.yres - 4 &&
                                 meta.page_transition[0] != '\0' &&
                                 strcmp(meta.page_transition, "instant") != 0);
                int blit_rc = use_trans
                    ? fb_blit_transition(&fb, gray_ptr, w, h, wf, flags,
                                         meta.page_transition, meta.orientation, seq)
                    : fb_blit_rect(&fb, x, y, w, h, gray_ptr, wf, flags);
                if (blit_rc == 0) {
                    log_msg("OK: blit seq=%u rect=(%u,%u %ux%u) wf=%u flash=%d trans=%s gz=%uB",
                            seq, x, y, w, h, wf, (flags & FLAG_FULL_FLASH) ? 1 : 0,
                            use_trans ? meta.page_transition : "instant", payload_len);
                } else {
                    const char *mode = (flags & FLAG_FULL_FLASH) ? "force" : "fast";
                    char cmd[128];
                    snprintf(cmd, sizeof(cmd),
                             "sh /mnt/us/dashboard/update_dashboard.sh %s >/dev/null 2>&1", mode);
                    (void)system(cmd);
                }
            }
        }

        if (r.fd >= 0) close(r.fd);
    }

    free(raw_buf);
    free(pay_buf);
    fb_close(&fb);
    return exit_code;
}
