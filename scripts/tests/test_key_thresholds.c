// SPDX-License-Identifier: GPL-2.0-or-later
// cc -std=gnu11 -Wall -Wextra -Werror scripts/tests/test_key_thresholds.c -o /tmp/test_key_thresholds
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <string.h>
#include <sys/types.h>

/* Only the fields used by the transaction, with a fake USB transport. */
typedef unsigned char u8;
struct razer_kbd_device {
    unsigned int transfers, writes, fail_at;
    bool ignore_write;
    u8 assignment[80];
    u8 status, size, profile;
};
struct razer_report {
    struct { u8 id; } transaction_id, command_id;
    u8 status, data_size, command_class, arguments[80];
};

#define RAZER_CMD_SUCCESSFUL 2

static struct razer_report get_razer_report(u8 cls, u8 cmd, u8 len)
{
    return (struct razer_report){.command_class = cls, .command_id.id = cmd, .data_size = len};
}

static int razer_send_payload_locked(struct razer_kbd_device *dev, struct razer_report *req,
                                     struct razer_report *resp)
{
    assert(req->transaction_id.id == 0xFF);
    if (++dev->transfers == dev->fail_at)
        return -ETIMEDOUT;

    *resp = *req;
    resp->status = dev->status;
    resp->data_size = dev->size;
    if (req->command_class == 5) {
        assert(req->command_id.id == 0x84 && req->data_size == 1 && !req->arguments[0]);
        resp->arguments[0] = dev->profile;
        return 0;
    }
    assert(req->command_class == 2 && req->data_size == 80);
    assert(!req->arguments[0] && req->arguments[1] == 31 && !req->arguments[2]);
    if (req->command_id.id == 0x92) {
        memcpy(resp->arguments, dev->assignment, 80);
    } else {
        assert(req->command_id.id == 0x12);
        assert(!memcmp(req->arguments + 5, dev->assignment + 5, 75));
        dev->writes++;
        if (!dev->ignore_write)
            memcpy(dev->assignment, req->arguments, 80);
    }
    return 0;
}

#include "../../driver/razerkbd_thresholds.h"

static void test_active_profile(void)
{
    struct razer_kbd_device dev = {.size = 1, .status = RAZER_CMD_SUCCESSFUL};

    assert(razer_read_active_profile(&dev) == -EIO);
    for (dev.profile = 1; dev.profile <= 5; dev.profile++)
        assert(razer_read_active_profile(&dev) == dev.profile);
    assert(razer_read_active_profile(&dev) == -EIO);
    dev.profile = 1;
    dev.size = 0;
    assert(razer_read_active_profile(&dev) == -EIO);
    dev.size = 1;
    dev.status = 1;
    assert(razer_read_active_profile(&dev) == -EIO);
    dev.fail_at = dev.transfers + 1;
    assert(razer_read_active_profile(&dev) == -ETIMEDOUT);
    assert(!dev.writes);
}

int main(void)
{
    struct razer_kbd_device dev = {
        .assignment = {0, 31, 0, 143, 111, 2, 2, 0, 4},
        .size = 80, .status = RAZER_CMD_SUCCESSFUL
    };
    u8 pair[2] = {0};
    const u8 invalid[][2] = {{14,5}, {251,5}, {15,4}, {15,6}, {143,134}, {0,0}};
    const loff_t invalid_offsets[] = {-2, 0, 28, 60, 63, 88, 112, 118, 124, 574};
    size_t i;

    test_active_profile();
    for (i = 0; i < sizeof(invalid_offsets) / sizeof(*invalid_offsets); i++)
        assert(razer_key_thresholds(&dev, invalid_offsets[i], pair, 2, false) == -EINVAL);
    for (i = 0; i < sizeof(invalid) / sizeof(*invalid); i++) {
        memcpy(pair, invalid[i], 2);
        assert(razer_key_thresholds(&dev, 62, pair, 2, true) == -EINVAL);
    }
    assert(razer_key_thresholds(&dev, 62, pair, 1, false) == -EINVAL);
    assert(razer_key_thresholds(&dev, 62, pair, 3, false) == -EINVAL);
    assert(dev.transfers == 0);
    assert(razer_key_thresholds(&dev, 62, pair, 2, false) == 2);
    assert(pair[0] == 143 && pair[1] == 111 && !dev.writes);
    pair[1] = 61;
    assert(razer_key_thresholds(&dev, 62, pair, 2, true) == 2);
    assert(dev.transfers == 4 && dev.writes == 1 && dev.assignment[4] == 61);
    pair[0] = 15;
    pair[1] = 5;
    dev.status = 1;
    assert(razer_key_thresholds(&dev, 62, pair, 2, true) < 0);
    dev.status = RAZER_CMD_SUCCESSFUL;
    dev.size = 8;
    assert(razer_key_thresholds(&dev, 62, pair, 2, true) < 0);
    dev.size = 80;
    for (i = 0; i < 3; i++) {
        dev.assignment[i]++;
        assert(razer_key_thresholds(&dev, 62, pair, 2, true) < 0);
        dev.assignment[i]--;
    }
    dev.assignment[5] = 3;
    assert(razer_key_thresholds(&dev, 62, pair, 2, true) == -EOPNOTSUPP);
    dev.assignment[5] = 2;
    dev.assignment[6] = 255;
    assert(razer_key_thresholds(&dev, 62, pair, 2, true) < 0);
    dev.assignment[6] = 2;
    dev.fail_at = dev.transfers + 2;
    assert(razer_key_thresholds(&dev, 62, pair, 2, true) == -ETIMEDOUT);
    assert(dev.writes == 1);
    dev.ignore_write = true;
    assert(razer_key_thresholds(&dev, 62, pair, 2, true) == -EIO);
    dev.ignore_write = false;
    assert(razer_key_thresholds(&dev, 62, pair, 2, true) == 2);
    pair[0] = 250;
    pair[1] = 240;
    assert(razer_key_thresholds(&dev, 62, pair, 2, true) == 2);
}
