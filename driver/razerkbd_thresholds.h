/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef DRIVER_RAZERKBD_THRESHOLDS_H_
#define DRIVER_RAZERKBD_THRESHOLDS_H_

/*
 * Huntsman V2 Analog (1532:0266), normal typing keys in AT-101 positions.
 * Each binary sysfs record contains raw press and release depths. Never
 * accept a caller-supplied profile, layer, function or HID usage.
 * Protocol: github.com/janeblower/easyrazer/blob/master/docs/en/devices/huntsman-v2-analog/protocol.md
 */
static bool razer_typing_key(loff_t id)
{
    return (id >= 1 && id <= 13) || (id >= 15 && id <= 29) ||
           (id >= 31 && id <= 43) || (id >= 45 && id <= 55) || id == 61;
}

static int razer_threshold_transfer(struct razer_kbd_device *dev,
                                     struct razer_report *request, struct razer_report *response)
{
    int err;

    request->transaction_id.id = 0xFF;
    err = razer_send_payload_locked(dev, request, response);
    if (err)
        return err < 0 ? err : -EIO;
    if (response->status != RAZER_CMD_SUCCESSFUL ||
        response->transaction_id.id != request->transaction_id.id)
        return -EIO;
    return 0;
}

/* Read the saved profile number without switching it or selecting a layer. */
static int razer_read_active_profile(struct razer_kbd_device *dev)
{
    struct razer_report request = get_razer_report(0x05, 0x84, 1);
    struct razer_report response = {0};
    int err;

    err = razer_threshold_transfer(dev, &request, &response);
    if (err)
        return err;
    if (response.data_size != 1 || response.arguments[0] < 1 || response.arguments[0] > 5)
        return -EIO;
    return response.arguments[0];
}

static int razer_read_assignment(struct razer_kbd_device *dev, u8 id, struct razer_report *response)
{
    struct razer_report request = get_razer_report(0x02, 0x92, 80);
    int err;

    /* Profile 0 is the RAM copy. The normal layer is 0. */
    request.arguments[1] = id;
    err = razer_threshold_transfer(dev, &request, response);
    if (err)
        return err;
    if (response->data_size < 9 || memcmp(request.arguments, response->arguments, 3))
        return -EIO;
    return 0;
}

/* Caller holds dev->lock for the entire read/modify/write/verify sequence. */
static ssize_t razer_key_thresholds(struct razer_kbd_device *dev, loff_t offset,
                                    u8 *pair, size_t count, bool write)
{
    struct razer_report request, response = {0};
    int err;

    if (count != 2 || (offset & 1) || !razer_typing_key(offset / 2))
        return -EINVAL;
    if (write && (pair[0] < 15 || pair[0] > 250 ||
                  pair[1] < 5 || pair[1] > pair[0] - 10))
        return -EINVAL;

    err = razer_read_assignment(dev, offset / 2, &response);
    if (err)
        return err;
    if (!write) {
        memcpy(pair, &response.arguments[3], 2);
        return count;
    }

    /* Only plain keyboard assignments (modifier + usage) can be rewritten. */
    if (response.arguments[5] != 0x02 || response.arguments[6] != 2)
        return -EOPNOTSUPP;

    request = get_razer_report(0x02, 0x12, 80);
    request.arguments[1] = offset / 2;
    memcpy(&request.arguments[3], pair, 2);
    memcpy(&request.arguments[5], &response.arguments[5], 4);
    err = razer_threshold_transfer(dev, &request, &response);
    if (err)
        return err;

    err = razer_read_assignment(dev, offset / 2, &response);
    if (err)
        return err;
    if (memcmp(request.arguments, response.arguments, 9))
        return -EIO;
    return count;
}

#endif
