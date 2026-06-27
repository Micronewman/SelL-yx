import ctypes
import os
import platform
import queue
import threading
import time
from ctypes import POINTER, Structure, byref, c_char, c_int, c_ubyte, c_uint, c_uint16, c_ushort, cast, pointer
from pathlib import Path
from typing import List, Optional

from .joints import HOME_POSITIONS, JOINTS, clamp_positions
from .settings import ROOT

STATUS_OK = 0
REGISTER_TARGET_POS = 0x06
REGISTER_TARGET_VEL = 0x07
REGISTER_CURRENT_POS = 0x03
REGISTER_CALI_MODE = 0x01


class CanFDConfig(Structure):
    _fields_ = [
        ("NomBaud", c_uint),
        ("DatBaud", c_uint),
        ("NomPres", c_ushort),
        ("NomTseg1", c_char),
        ("NomTseg2", c_char),
        ("NomSJW", c_char),
        ("DatPres", c_char),
        ("DatTseg1", c_char),
        ("DatTseg2", c_char),
        ("DatSJW", c_char),
        ("Config", c_char),
        ("Model", c_char),
        ("Cantype", c_char),
    ]


class CanFDMsg(Structure):
    _fields_ = [
        ("ID", c_uint),
        ("TimeStamp", c_uint),
        ("FrameType", c_ubyte),
        ("DLC", c_ubyte),
        ("ExternFlag", c_ubyte),
        ("RemoteFlag", c_ubyte),
        ("BusSatus", c_ubyte),
        ("ErrSatus", c_ubyte),
        ("TECounter", c_ubyte),
        ("RECounter", c_ubyte),
        ("Data", c_ubyte * 64),
    ]


class DevInfo(Structure):
    _fields_ = [
        ("HW_Type", c_char * 32),
        ("HW_Ser", c_char * 32),
        ("HW_Ver", c_char * 32),
        ("FW_Ver", c_char * 32),
        ("MF_Date", c_char * 32),
    ]


DLC_LENGTHS = [0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 32, 48, 64]


class HardwareUnavailable(RuntimeError):
    pass


class SimulationAdapter:
    name = "simulation"

    def __init__(self):
        self.connected = False

    def connect(self) -> bool:
        self.connected = True
        return True

    def close(self) -> None:
        self.connected = False

    def send_positions(self, positions: List[float], speed: int = 110) -> None:
        return None

    def read_positions(self) -> Optional[List[float]]:
        return None


class HCanbusAdapter:
    name = "hcanbus"

    def __init__(self, side: str = "right", canfd_device: int = 0):
        self.side = side
        self.canfd_device = int(canfd_device)
        self.channel = 0
        self.device_id = 0x02 if side == "left" else 0x01
        self.dll = None
        self.connected = False
        self._io_lock = threading.RLock()
        self._worker_queue: "queue.Queue[tuple]" = queue.Queue()
        self._worker_thread: Optional[threading.Thread] = None
        self._worker_stop = threading.Event()

    def connect(self) -> bool:
        self._start_worker()
        return self._call_worker(self._connect_direct)

    def _connect_direct(self) -> bool:
        dll_path = self._find_dll()
        if not dll_path:
            raise HardwareUnavailable("未找到 HCanbus.dll，可设置 O20_CANFD_DLL 指向 demo 内的 DLL")
        if hasattr(os, "add_dll_directory"):
            try:
                os.add_dll_directory(str(dll_path.parent))
            except Exception:
                pass
        with self._io_lock:
            self.dll = ctypes.cdll.LoadLibrary(str(dll_path))
            self._configure_dll_signatures()
            scan_count = int(self.dll.CAN_ScanDevice())
            if scan_count <= 0:
                raise HardwareUnavailable("未扫描到 CANFD 适配器")
            if self.dll.CAN_OpenDevice(self.canfd_device) != STATUS_OK:
                raise HardwareUnavailable("CANFD 设备打开失败，可能被其他程序占用")
            devinfo = DevInfo()
            try:
                self.dll.CAN_ReadDevInfo(self.canfd_device, byref(devinfo))
            except Exception:
                pass
            config = CanFDConfig(
                1000000,
                5000000,
                0x0,
                0x0,
                0x0,
                0x0,
                0x0,
                0x0,
                0x0,
                0x0,
                0x04,
                0x0,
                0x1,
            )
            if self.dll.CANFD_Init(self.canfd_device, byref(config)) != STATUS_OK:
                self.close()
                raise HardwareUnavailable("CANFD 初始化失败")
            self.dll.CAN_SetFilter(self.canfd_device, self.channel, 0, 0, 0, 0, 1)
            self.connected = True
        self.send_velocities([60] * len(JOINTS))
        self._send_positions_direct([0] * len(JOINTS), speed=60)
        time.sleep(0.1)
        self._set_calibration_mode_direct(1)
        time.sleep(1.0)
        self._send_positions_direct(HOME_POSITIONS, speed=60)
        return True

    def _start_worker(self) -> None:
        if self._worker_thread and self._worker_thread.is_alive():
            return
        self._worker_stop.clear()
        self._worker_thread = threading.Thread(target=self._worker_loop, name="o20-canfd-worker", daemon=True)
        self._worker_thread.start()

    def _worker_loop(self) -> None:
        while not self._worker_stop.is_set():
            item = self._worker_queue.get()
            if item is None:
                return
            func, args, result_queue = item
            try:
                result_queue.put((True, func(*args)))
            except Exception as exc:
                result_queue.put((False, exc))

    def _call_worker(self, func, *args):
        if threading.current_thread() is self._worker_thread:
            return func(*args)
        result_queue: "queue.Queue[tuple]" = queue.Queue(maxsize=1)
        self._worker_queue.put((func, args, result_queue))
        ok, result = result_queue.get()
        if ok:
            return result
        raise result

    def _configure_dll_signatures(self) -> None:
        self.dll.CAN_ScanDevice.argtypes = []
        self.dll.CAN_ScanDevice.restype = c_int
        self.dll.CAN_OpenDevice.argtypes = [c_uint]
        self.dll.CAN_OpenDevice.restype = c_int
        self.dll.CAN_CloseDevice.argtypes = [c_uint]
        self.dll.CAN_CloseDevice.restype = c_int
        self.dll.CAN_ReadDevInfo.argtypes = [c_uint, POINTER(DevInfo)]
        self.dll.CAN_ReadDevInfo.restype = c_int
        self.dll.CANFD_Init.argtypes = [c_uint, POINTER(CanFDConfig)]
        self.dll.CANFD_Init.restype = c_int
        self.dll.CAN_SetFilter.argtypes = [c_uint, c_uint, c_uint, c_uint, c_uint, c_uint, c_uint]
        self.dll.CAN_SetFilter.restype = c_int
        self.dll.CANFD_Transmit.argtypes = [c_uint, POINTER(CanFDMsg), c_uint, c_uint]
        self.dll.CANFD_Transmit.restype = c_int
        self.dll.CANFD_Receive.argtypes = [c_uint, POINTER(CanFDMsg), c_uint, c_uint]
        self.dll.CANFD_Receive.restype = c_int

    def close(self) -> None:
        if self._worker_thread and self._worker_thread.is_alive():
            try:
                self._call_worker(self._close_direct)
            finally:
                self._worker_stop.set()
                self._worker_queue.put(None)
                self._worker_thread.join(timeout=1)
                self._worker_thread = None
            return
        self._close_direct()

    def _close_direct(self) -> None:
        with self._io_lock:
            if self.dll:
                try:
                    self.dll.CAN_CloseDevice(self.canfd_device)
                except Exception:
                    pass
        self.connected = False

    def send_positions(self, positions: List[float], speed: int = 110) -> None:
        return self._call_worker(self._send_positions_direct, positions, speed)

    def _send_positions_direct(self, positions: List[float], speed: int = 110) -> None:
        if not self.connected:
            return
        with self._io_lock:
            self._send_velocities_direct([speed] * len(JOINTS))
            payload = bytearray()
            for value in clamp_positions(positions):
                payload.extend(int(round(value)).to_bytes(2, byteorder="little", signed=True))
            self._send_register(REGISTER_TARGET_POS, bytes(payload), True)

    def send_velocities(self, velocities: List[int]) -> None:
        return self._call_worker(self._send_velocities_direct, velocities)

    def _send_velocities_direct(self, velocities: List[int]) -> None:
        if not self.connected:
            return
        with self._io_lock:
            payload = bytearray()
            for value in velocities[: len(JOINTS)]:
                clamped = max(0, min(60, int(value)))
                payload.extend(clamped.to_bytes(2, byteorder="little", signed=False))
            self._send_register(REGISTER_TARGET_VEL, bytes(payload), True)

    def set_calibration_mode(self, mode: int = 1) -> None:
        return self._call_worker(self._set_calibration_mode_direct, mode)

    def _set_calibration_mode_direct(self, mode: int = 1) -> None:
        if not self.connected:
            return
        with self._io_lock:
            self._send_register(REGISTER_CALI_MODE, bytes([mode & 0xFF]), True)

    def read_positions(self, timeout_ms: int = 100) -> Optional[List[float]]:
        return self._call_worker(self._read_positions_direct, timeout_ms)

    def _read_positions_direct(self, timeout_ms: int = 100) -> Optional[List[float]]:
        if not self.connected:
            return None
        if not self._io_lock.acquire(blocking=False):
            return None
        try:
            self._send_register(REGISTER_CURRENT_POS, b"", False)
            time.sleep(0.02)
            messages = self._receive(timeout_ms)
        except Exception:
            return None
        finally:
            self._io_lock.release()
        for frame_id, data in messages:
            register = (frame_id >> 13) & 0xFF
            if register != REGISTER_CURRENT_POS or len(data) < 34:
                continue
            values = []
            for i in range(0, 34, 2):
                values.append(float(int.from_bytes(data[i:i + 2], byteorder="little", signed=True)))
            return clamp_positions(values[: len(JOINTS)])
        return None

    def _find_dll(self) -> Optional[Path]:
        candidates = [
            os.environ.get("O20_CANFD_DLL", ""),
            str(ROOT / "demo" / "O20_hand_ui_canfd_release_2026_04_27" / "_internal" / "HCanbus.dll"),
            str(ROOT / "HCanbus.dll"),
        ]
        if not platform.system().lower().startswith("win"):
            return None
        for candidate in candidates:
            if candidate and Path(candidate).exists():
                return Path(candidate)
        return None

    def _frame_id(self, register: int, is_write: bool) -> int:
        return (self.device_id << 21) | (register << 13) | ((1 if is_write else 0) << 12)

    def _send_register(self, register: int, data: bytes, is_write: bool) -> bool:
        data_len = min(len(data), 64)
        msg_data = (c_ubyte * 64)()
        for index, value in enumerate(data[:data_len]):
            msg_data[index] = value
        msg = CanFDMsg(
            self._frame_id(register, is_write),
            0,
            4,
            _dlc_from_length(data_len),
            1,
            0,
            0,
            0,
            0,
            0,
            msg_data,
        )
        ret = self.dll.CANFD_Transmit(self.canfd_device, byref(msg), 1, 200)
        return ret >= 1

    def _receive(self, timeout_ms: int = 100) -> List[tuple[int, bytes]]:
        class CanFDMsgArray(Structure):
            _fields_ = [("SIZE", c_uint16), ("STRUCT_ARRAY", POINTER(CanFDMsg))]

            def __init__(self, count: int):
                self._array = (CanFDMsg * count)()
                self.STRUCT_ARRAY = cast(pointer(self._array), POINTER(CanFDMsg))
                self.SIZE = count

        buffer = CanFDMsgArray(128)
        ret = self.dll.CANFD_Receive(self.canfd_device, byref(buffer.STRUCT_ARRAY[0]), 128, timeout_ms)
        messages: List[tuple[int, bytes]] = []
        if ret <= 0:
            return messages
        for index in range(ret):
            msg = buffer.STRUCT_ARRAY[index]
            if msg.DLC >= len(DLC_LENGTHS):
                continue
            data = bytes(msg.Data[: DLC_LENGTHS[msg.DLC]])
            messages.append((int(msg.ID), data))
        return messages


def _dlc_from_length(length: int) -> int:
    for dlc, dlc_len in enumerate(DLC_LENGTHS):
        if length <= dlc_len:
            return dlc
    return 15
