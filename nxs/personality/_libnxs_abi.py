# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The pod client's slice of libnxs-pod's C ABI (`nxs_device.h`): the structs
the pod functions fill and their signatures, registered with the library's
loader (`nxs.personality._libnxs_device`)."""

from __future__ import annotations

import ctypes

from nxs._libnxs import _Refusal

_NAME_LEN = 32
_UNIT_LEN = 16
_SERIAL_LEN = 32
_VERSION_LEN = 64
_MAX_PARAM_VALUES = 16
_SAMPLE_DATA_MAX = 128
_SHA256_LEN = 32


class _Identity(ctypes.Structure):
    _fields_ = [("serial", ctypes.c_char * _SERIAL_LEN), ("fw_major", ctypes.c_uint8),
                ("fw_minor", ctypes.c_uint8), ("fw_patch", ctypes.c_uint8),
                ("fw_describe", ctypes.c_char * _VERSION_LEN),
                ("fw_confirmed", ctypes.c_int8), ("release", ctypes.c_uint32),
                ("module_kind", ctypes.c_uint8)]


class _State(ctypes.Structure):
    _fields_ = [("status", ctypes.c_uint8), ("vm_state", ctypes.c_uint8),
                ("error_code", ctypes.c_uint8), ("runner_state", ctypes.c_uint8),
                ("probe_retries", ctypes.c_uint8), ("sample_size", ctypes.c_uint8),
                ("sample_count", ctypes.c_uint16), ("descriptor_epoch", ctypes.c_uint16),
                ("personality_name", ctypes.c_char * _NAME_LEN)]


class _ParamInfo(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char * _NAME_LEN), ("param_type", ctypes.c_uint8),
                ("kind", ctypes.c_uint8), ("default_value", ctypes.c_uint32),
                ("current", ctypes.c_uint32), ("num_values", ctypes.c_uint8),
                ("values", ctypes.c_uint32 * _MAX_PARAM_VALUES), ("unit", ctypes.c_char * _UNIT_LEN)]


class _OutputInfo(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char * _NAME_LEN), ("field_type", ctypes.c_uint8),
                ("byte_order", ctypes.c_uint8), ("semantic", ctypes.c_uint8),
                ("count", ctypes.c_uint16), ("byte_offset", ctypes.c_uint16),
                ("scale", ctypes.c_double), ("offset", ctypes.c_double),
                ("unit", ctypes.c_char * _UNIT_LEN)]


class _StreamOpts(ctypes.Structure):
    _fields_ = [("poll_hz", ctypes.c_uint32), ("every_nth", ctypes.c_uint16)]


class _Sample(ctypes.Structure):
    _fields_ = [("timestamp_us", ctypes.c_uint64), ("host_ns", ctypes.c_uint64),
                ("seq", ctypes.c_uint16), ("len", ctypes.c_uint8),
                ("data", ctypes.c_uint8 * _SAMPLE_DATA_MAX)]


class _TimeExchange(ctypes.Structure):
    """`nxs_time_exchange.h`, a header of the library's own."""
    _fields_ = [("sent_ns", ctypes.c_int64), ("landed_ns", ctypes.c_int64), ("device_us", ctypes.c_uint64)]


class _TimeSyncFit(ctypes.Structure):
    _fields_ = [("len", ctypes.c_uint32), ("bytes", ctypes.c_uint8 * 65536)]


class _TimeSync(ctypes.Structure):
    _fields_ = [("offset_us", ctypes.c_int64), ("bound_us", ctypes.c_uint32),
                ("rate_ppb", ctypes.c_int32), ("valid_for_us", ctypes.c_uint32),
                ("source", ctypes.c_uint8), ("valid", ctypes.c_uint8)]


class _CalProgress(ctypes.Structure):
    _fields_ = [("state", ctypes.c_uint8), ("coverage", ctypes.c_uint8), ("result", ctypes.c_uint8)]


class _Commission(ctypes.Structure):
    _fields_ = [("node_id", ctypes.c_uint16), ("topic_ids", ctypes.c_uint16 * 9),
                ("can_bitrate", ctypes.c_uint32), ("can_data_bitrate", ctypes.c_uint32),
                ("can_term", ctypes.c_uint8)]


class _XferState(ctypes.Structure):
    _fields_ = [("phase", ctypes.c_uint8), ("type", ctypes.c_uint8), ("error", ctypes.c_uint8)]


class _Diag(ctypes.Structure):
    _fields_ = [("drdy_coalesced", ctypes.c_uint32), ("ingress_rejects", ctypes.c_uint32),
                ("cmd_queue_overflows", ctypes.c_uint32), ("vm_io_errors", ctypes.c_uint32),
                ("probe_failures", ctypes.c_uint32)]


class _Model(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char * _NAME_LEN), ("sha256", ctypes.c_uint8 * _SHA256_LEN)]


class _SocketInfo(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char * _NAME_LEN), ("crc", ctypes.c_uint32),
                ("state", ctypes.c_uint8), ("model", ctypes.c_uint8),
                ("num_params", ctypes.c_uint8), ("num_outputs", ctypes.c_uint8),
                ("i2c_addr", ctypes.c_uint8), ("held", ctypes.c_uint8), ("error_code", ctypes.c_uint8)]


_PROGRESS_FN = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t)


def _declare_pod(lib: ctypes.CDLL) -> None:
    u8p = ctypes.POINTER(ctypes.c_uint8)
    pod = ctypes.c_void_p
    lib.nxs_device_open_i2c.restype = ctypes.c_void_p
    lib.nxs_device_open_i2c.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.POINTER(ctypes.c_int)]
    lib.nxs_device_close.restype = None
    lib.nxs_device_close.argtypes = [pod]
    lib.nxs_device_last_refusal.restype = None
    lib.nxs_device_last_refusal.argtypes = [pod, ctypes.POINTER(_Refusal)]
    lib.nxs_device_open_can.restype = ctypes.c_void_p
    lib.nxs_device_open_can.argtypes = [ctypes.c_char_p, ctypes.c_uint8, ctypes.c_uint8,
                                      ctypes.c_uint8, ctypes.POINTER(ctypes.c_int)]
    lib.nxs_device_open_serial.restype = ctypes.c_void_p
    lib.nxs_device_open_serial.argtypes = [ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint8,
                                         ctypes.c_uint8, ctypes.POINTER(ctypes.c_int)]
    lib.nxs_device_caps.restype = ctypes.c_uint32
    lib.nxs_device_caps.argtypes = [pod]
    lib.nxs_stream_open.restype = ctypes.c_void_p
    lib.nxs_stream_open.argtypes = [pod, ctypes.POINTER(_StreamOpts),
                                    ctypes.POINTER(ctypes.c_int)]
    lib.nxs_stream_next.restype = ctypes.c_int
    lib.nxs_stream_next.argtypes = [ctypes.c_void_p, ctypes.c_uint64, ctypes.POINTER(_Sample)]
    lib.nxs_stream_lost.restype = ctypes.c_int64
    lib.nxs_stream_lost.argtypes = [ctypes.c_void_p]
    lib.nxs_stream_hold_ns.restype = ctypes.c_int64
    lib.nxs_stream_hold_ns.argtypes = [ctypes.c_void_p]
    lib.nxs_stream_close.restype = None
    lib.nxs_stream_close.argtypes = [ctypes.c_void_p]
    for name, args in (("nxs_device_link_dropped", [pod]),
                       ("nxs_device_probe", [pod]),
                       ("nxs_device_read_identity", [pod, ctypes.POINTER(_Identity)]),
                       ("nxs_device_identify", [pod]),
                       ("nxs_device_read_state", [pod, ctypes.POINTER(_State)]),
                       ("nxs_device_name_transient", [pod, ctypes.c_uint8, ctypes.c_char_p]),
                       ("nxs_device_vm_run", [pod]),
                       ("nxs_device_vm_stop", [pod]),
                       ("nxs_device_vm_reset", [pod, ctypes.c_uint32]),
                       ("nxs_device_clear_store", [pod]),
                       ("nxs_device_param", [pod, ctypes.c_uint16, ctypes.POINTER(_ParamInfo)]),
                       ("nxs_device_output", [pod, ctypes.c_uint8, ctypes.POINTER(_OutputInfo)]),
                       ("nxs_device_set_param", [pod, ctypes.c_uint16, ctypes.c_uint32]),
                       ("nxs_device_decimation", [pod, ctypes.c_uint8,
                                                ctypes.POINTER(ctypes.c_uint16)]),
                       ("nxs_device_set_decimation", [pod, ctypes.c_uint8, ctypes.c_uint16]),
                       ("nxs_device_sample_fifo_depth", [pod, ctypes.POINTER(ctypes.c_uint32),
                                                       ctypes.POINTER(ctypes.c_uint32)]),
                       ("nxs_device_set_sample_fifo_depth", [pod, ctypes.c_uint32]),
                       ("nxs_device_time_sync", [pod, ctypes.c_uint8, ctypes.c_uint32,
                                               ctypes.POINTER(_TimeSync)]),
                       ("nxs_device_time_sync_push", [pod, ctypes.POINTER(_TimeSync)]),
                       ("nxs_device_time_sync_read", [pod, ctypes.POINTER(_TimeSync)]),
                       ("nxs_device_time_us", [pod, ctypes.POINTER(ctypes.c_uint64)]),
                       ("nxs_device_time_exchange", [pod, ctypes.POINTER(_TimeExchange)]),
                       ("nxs_device_time_sync_fit", [pod, ctypes.POINTER(_TimeSyncFit)]),
                       ("nxs_device_time_sync_adopt", [pod, ctypes.POINTER(_TimeSyncFit)]),
                       ("nxs_device_calibration", [pod, u8p, ctypes.c_size_t,
                                                 ctypes.POINTER(ctypes.c_size_t),
                                                 ctypes.POINTER(ctypes.c_uint8)]),
                       ("nxs_device_set_calibration", [pod, u8p, ctypes.c_size_t, ctypes.c_int]),
                       ("nxs_device_cal_gyro", [pod]),
                       ("nxs_device_cal_mag_start", [pod]),
                       ("nxs_device_cal_mag_stop", [pod]),
                       ("nxs_device_cal_abort", [pod]),
                       ("nxs_device_cal_progress", [pod, ctypes.POINTER(_CalProgress)]),
                       ("nxs_device_cal_save", [pod]),
                       ("nxs_device_cal_discard", [pod]),
                       ("nxs_device_commission_read", [pod, ctypes.POINTER(_Commission)]),
                       ("nxs_device_commission", [pod, ctypes.POINTER(_Commission)]),
                       ("nxs_device_can_term", [pod, ctypes.POINTER(ctypes.c_uint8)]),
                       ("nxs_device_set_can_term", [pod, ctypes.c_uint8]),
                       ("nxs_device_push_firmware", [pod, ctypes.c_char_p, ctypes.c_size_t,
                                                   _PROGRESS_FN, ctypes.c_void_p]),
                       ("nxs_device_confirm_firmware", [pod]),
                       ("nxs_device_xfer_state", [pod, ctypes.POINTER(_XferState)]),
                       ("nxs_device_xfer_abort", [pod]),
                       ("nxs_device_recover", [pod]),
                       ("nxs_device_reboot", [pod]),
                       ("nxs_device_read_diag", [pod, ctypes.POINTER(_Diag)]),
                       ("nxs_device_read_cam_runs", [pod, ctypes.POINTER(ctypes.c_uint32)]),
                       ("nxs_device_read_diag_counter",
                        [pod, ctypes.c_uint8, ctypes.POINTER(ctypes.c_uint32)]),
                       ("nxs_device_read_model", [pod, ctypes.POINTER(_Model)]),
                       ("nxs_device_push_model", [pod, ctypes.POINTER(_Model), ctypes.c_char_p,
                                                ctypes.c_size_t]),
                       ("nxs_device_upload", [pod, ctypes.c_char_p, ctypes.c_size_t]),
                       ("nxs_device_upload_to_socket", [pod, ctypes.c_uint8, ctypes.POINTER(_Model),
                                                        ctypes.c_char_p, ctypes.c_size_t]),
                       ("nxs_device_save", [pod]),
                       ("nxs_device_activate", [pod, ctypes.c_uint8]),
                       ("nxs_device_read_log", [pod, ctypes.c_char_p, ctypes.c_size_t]),
                       ("nxs_device_delete", [pod, ctypes.c_uint8]),
                       ("nxs_device_socket_info", [pod, ctypes.c_uint8, ctypes.POINTER(_SocketInfo)]),
                       ("nxs_device_personality_info", [pod, ctypes.c_uint8, u8p, ctypes.c_size_t,
                                                      ctypes.POINTER(ctypes.c_size_t)])):
        fn = getattr(lib, name)
        fn.restype = ctypes.c_int
        fn.argtypes = args


from nxs.personality import _libnxs_device as _device  # noqa: E402

_device._DECLARERS.append(_declare_pod)
if _device._lib is not None:
    _declare_pod(_device._lib)


