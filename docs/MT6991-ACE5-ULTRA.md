# MT6991（OnePlus Ace 5 Ultra / PLC110）移植文档（slot_c 路线）

> 本文记录当前 `slot_c` 分支的移植方式、验证状态与已知缺口。
> 地址约定：除特别说明外为 **bin 偏移**；`file = bin + 0x200`；
> `VA = bin + 0xFFFF000090700000`。未标注真机验证的内容仅代表离线/静态结论。

## 1. 设备、基线与分支

| 项目 | 值 |
|---|---|
| 设备 | OnePlus Ace 5 Ultra（PLC110） |
| SoC / 架构 | MediaTek MT6991 / ARM64（LK2） |
| 固件 | ColorOS 16.0.8.300（CN01），profile ID：`plc110-16.0.8.300` |
| 设备 profile | `profiles/devices/oneplus/ace-5-ultra/device.toml` |
| 固件 profile | `profiles/devices/oneplus/ace-5-ultra/fw/plc110-16.0.8.300.toml` |
| 工作槽 / 兜底槽 | `lk_a` / `lk_b` |
| 槽区路线 | `slot_c/` 单源 C11 SLTX（非 Python 槽） |
| 上游基线 | `main`（PR #5 已以 `54c3f47` 并入；旧 `feat/mt6991-slot-c-pr` 已归档） |
| PR 基线 | 原厂 `lk.img`，10,727,424 B，SHA-256 `db710b7486676c2dadd9ba3abf0c56892b2a06a95ecebc61f6de5ba525983363` |
| 伪回锁 / 本地构建分支 | `feat/mt6991-slot-c-relock`（从最新上游 main 叠加伪回锁 delta 重建；旧 `feat/mt6991-slot-c` 已归档） |
| 伪回锁基线 | 旧 universal-patched 基线，SHA-256 `808d7311c0c6e3b4b9174c90ad255d42dd309ebae0062096863de5a9b9d7eb8c` |
| profile 补丁数 | 上游 main **46** 条；relock 分支 **42** 条 |
| 上游基线原则 | 不依赖 `lk-universal-patch.py`；Orange Skip 与 UFS SWP 旁路是显式 Forge [[patch]]；锁状态伪回锁补丁不在上游分支 |

上游 main 与 relock 分支共享同一套 `slot_c`、镜像补丁生成器、UI 与 P5 RAM 引导代码；区别只在基线镜像与 profile 的补丁/校验元数据。

## 2. 当前状态

### 2.1 真机已验证

- **C 槽 L3 UI（relock 镜像）**：Aurora / Classic 双主题、1272x2800 布局、按键、A/B 重试次数动态显示与工具页“重置重试次数 / 切换活动槽位”、启动横幅摄像头避让、重启/关机 ABI 均已上机确认。
- **P5 RAM `fastboot boot`**：在 Ace 5 Ultra 上执行 `fastboot boot boot_a.img`（64 MiB 镜像），设备端返回 `C-SLOT:FBBOOT_OK` 并继续原厂启动流程，主机侧拿到 `OKAY`。该次实测使用 relock 基线镜像。
- **Classic / pro 首次绘制修复与热更新路径（真机）**：通过 `scripts/slot_ctl.py install-fbui --style pro` 热更新后重启，完整 Classic 菜单直接显示、无需按音量键；确认了首次绘制兜底修复，也证明 `install-fbui` 热更新路径本身正常。
- **L1 基础能力（既有 MT6991 镜像验证）**：`oem stg1 q/r`、`oem stg1 remote 0x1/0x3/0x4/0x100`、`fastboot fetch`、`expdb` 整镜像解析与 AEE gate 逻辑均在先前 MT6991 镜像/日志中验证过；当前分支保留同一套镜像补丁。

### 2.2 离线验证

- `verify/run_all.py`（PR 分支，push 前最终运行）：**18/19 PASS，0 FAIL，1 SKIP（EMU_V24，未配置本地原厂镜像）**。
  - 新增并接入：`EMU_FBUI_REMOTE`、`EMU_MT6991_LOADER`、`EMU_MT6991_FETCH`、`EMU_MT6991_SLOT_C`；缺少本地 MT6991 基线时 loader/fetch 输出 `SKIP:` 并按 SKIP 统计。
  - `--device mt6991` 可选择 core + MT6991 标签检查；`--fast` 跳过 heavy 项；`--jobs N` 并行。
- `scripts/port_wizard.py build-verify --stock out/mt6991/base/lk_acc5u_stock.img --allow-skip G5`：PASS（PR 分支）。
- `verify/emu_mt6991_slot_c.py`：PASS（ambient + pro，含 P5 暂存/延迟映射/AVB 合成/预加载/bdev 钩子与负控制）。
- `verify/emu_mt6991_loader.py` / `emu_mt6991_fetch.py`：PASS（PR 分支原厂基线断言：Orange/UFS 保留、伪回锁偏移未触碰）。

### 2.3 未完成或待验证

- **PR 原厂基线镜像的整机复验**：P5 真机证据来自 relock 基线镜像；PR 分支使用原厂 stock 基线 + 显式 Orange/UFS 补丁，代码路径相同，但最终仍需刷 PR 分支镜像做一次完整真机回归。
- **UEFI / EFI1 交棒**：缺 MT6991 UEFI 固件与 mailbox 消费者，且存在布局/地址冲突（见 §4.4）；当前 `.efi` 输入在 C 槽内 fail-closed。
- **AEE/WDT panic 主动触发**：gate 代码与离线仿真已完成，尚未制造真实 AEE/WDT 事件做真机闭环。
- **`remote 0x2`（RESET_AB_RETRY）**：C 槽与工具页路径均实现并通过仿真；UI 重置已上机，主机远程 `0x2` 未单独做终态验证。
- **`slot_ctl policy` 的 MT6991 热更新**：当前 `slot_ctl install-fbui` 已支持 `slot_c` 构建/安装；POLICY 热更新路径仍以旧参考机流程为主，未作为 MT6991 已验证项。

## 3. 架构与启动链路

两区架构与通用事件模型见 [跨架构 C 槽区开发指南](./SLOT-C-GUIDE_zh-CN.md)：镜区保持原厂启动链并负责加载，工作槽尾部承载可替换的 `SLTX`、`AMBA v2` 与 `POLICY`。

```text
MT6991 LK container (bin 0x0..0xA3AA80)
+--------------------------------------------------------------+
| stock LK text/data (hooks + caves + L1 API table)            |
|   early boot 0x3930 -> loader 0xD9458                         |
|   fastboot register 0xCA7C -> 0x2F00                          |
|   pre-notify gate 0x130EC -> 0xD9800                          |
|   write guard 0xD04C -> 0x1C10                                |
+--------------------------------------------------------------+
work slot lk_a (16 MiB; tools only write lk_a):
  0xB00000  SLTX header+body (<= 64 KiB body)
  0xB20000  AMBA v2 asset pack
  0xBF0000  POLICY page (32 B, own 4 KiB page)
+--------------------------------------------------------------+
fallback slot lk_b: stock image, never written by tools.
```

启动/运行主要路径：

```text
Preloader -> Stock LK entry
  drv_video_init site (bin 0x3930)
    -> loader 0xD9458 -> read SLTX/POLICY from lk_a -> map RO+X arena
    -> slot_entry(base, len, &api, event, arg)
  fastboot registration site (bin 0xCA7C -> 0x2F00)
    -> register boot / fetch: / oem stg1
  usb_init site (bin 0xE748) -> one-shot independent ticker thread
    -> every 30 ms: wdt_pet + key edge + EVT_FASTBOOT_TICK(3)
  pre-notify gate (bin 0x130EC -> 0xD9800)
    -> AEE/WDT reason check -> POLICY CRC32 -> ticket/AUTO_BOOT
    -> EVT_BOOT_BANNER(4) -> notify_enter_fastboot / notify_boot_linux
```

槽事件 ABI：`slot_entry(x0=slot_base, w1=slot_len, x2=&L1ApiTable, w3=event, x4=arg)`。
MT6991 的 `L1ApiTable` 为 **28 项（224 B）**：前 26 项冻结 ABI 不变，随后追加 `+0xD0 vol_down_key_check` 与 `+0xD8 dprintf`（日志入口）。`UiState` 仍为 64 B。

`slot_c` 专用约定：

- SLTX 运行区为 2 MiB 对齐 arena；`[base, base+0x200000)` 为 RO+X，`[base+0x200000, base+0x210000)` 为 64 KiB RW。
- `SlotUiExt`（`LXE3`）放在 `UiState + [slot_c].ui_ext_off`，MT6991 为 `0x40`。
- P5 暂存状态放在 RW arena 的 `base+0x200100`；镜像地址另行传入，不进入 UI 扩展结构。
- ticker / UI 动画 / AOD / USB 状态栏使用 **30 ms** tick（`TICK_INTERVAL_MS=30`）。

## 4. 内存布局、cave 与地址

### 4.1 alias 与工作槽

- alias 基址：`0xFFFF000090700000`（与 Z8 的 `0xFFFF000080000000` 不同）。
- LK 容器结束：`0xA3AA80`；默认槽位 `0x700000/0x7F0000` 会撞 `lk_dtbo`，因此改用 §1 profile 中的 `0xB00000/0xB20000/0xBF0000`。
- `build/orchestrate.py::symbol_map()` 中 `kind="imm"` 必须按绝对常量处理，不能与 alias 再或。
- MT6991 `[bdev] read_off=0x70 / read_block_off=0x78`；framebuffer 紧排（`stride_align_px=1`）；`[fastboot] mblock_align=0x10000 / defer_stage_map=true`。

### 4.2 代码区入口（当前 slot_c 分支）

文本尾 zero cave `0xD9458..0xDA000` 的入口由 `emit_mt6991_minimal_patches()` 按地址排序并逐项断言；新增入口前必须先看剩余空间：

| 入口 | bin 范围 |
|---|---:|
| `mt6991_boot_slot_loader` | `0xD9458..0xD97FC` |
| `mt6991_prenotify_gate_entry` | `0xD9800..0xD996D` |
| `mt6991_fastboot_fetch_entry` | `0xD99F4..0xD9C40` |
| `mt6991_l1_api_table` | `0xD9C64..0xD9D44` |
| `mt6991_ramboot_ext`（静态 L1ApiExtV2，88 B） | `0xD9D44..0xD9D9C` |
| `mt6991_fastboot_logo_entry` | `0xD9E08..0xD9E7C` |
| `mt6991_dputc_entry` | `0xD9E7C..0xD9F1C` |
| `mt6991_reboot_ticket_entry` | `0xD9F1C..0xD9F74` |
| `mt6991_crc32_ieee` | `0xD9F74..0xD9FBC` |
| `mt6991_fastboot_publish_fetch_entry` | `0xD9FBC..0xD9FFC` |

其他已使用的 `.text` 零区：

- `0x1788..0x2000`：tick dispatcher（`0x1788`）、ticker start（`0x1820`）、ticker thread（`0x1900`）、post-OKAY delay（`0x1B00`）、getvar 入口（`0x1B30`）、write guard（`0x1C10`）、usb progress（`0x1D20`）、SlotUiExt init/wrappers（`0x1E10`）。
- `0x2788..0x3400`：oem stg1 executor（`0x2788`）、USB telemetry wrappers（`0x2AA8..0x2DF0`）、banner dispatcher（`0x2DF0`）、命令注册 trampoline（`0x2F00`）。
- 数据零区 `0x1B5D74..0x1B5E98` 可写但 **NX**：ticker event / started / pause 位于 `0x1B5D74..0x1B5DC0`，不能放代码；P5 的 ext 已放在只读 text cave `0xD9D44`，不放这里。

### 4.3 关键硬件/原厂符号（bin 偏移）

| 名称 | 地址/值 | 说明 |
|---|---|---|
| `fastboot_register` | `0xA2EC` | 命令注册 |
| `okay` / `fail` / `info` | `0xA6D8` / `0xA698` / `0xA5E8` | fastboot 响应 |
| `fastboot send` | `0xE588` | 原始发送 |
| `fastboot_publish` | `0xA3C0` | 发布变量（max-fetch-size 钩子） |
| `bio_open_label` / `bio_read` / `bio_close` | `0x84318` / `0x843AC` / `0x8429C` | 分区只读 |
| `mblock_alloc` | `0x177BC` | 需 64 KiB 对齐 |
| `vmm_alloc_physical` / `vmm_free_region` | `0x83D54` / `0x84120` | 延迟暂存映射 |
| `kernel_aspace` | `0x908F9138` | LK 内核地址空间 |
| `avb_ops` | `0x908A5A08` | AvbOps（`+0x20` 为 `get_preloaded_partition`） |
| `ccci_init` / 提前调用点 | `0x2F7BC` / `0xAF68` | 跳过 fastboot app 提前初始化 |
| `wdt_pet` / `wdt_setlen` | `0x46C8C` / `0x46CAC` | 喂狗与超时窗口 |
| run fastboot boot dispatch | `0x1A00` | `EVT_FASTBOOT_BOOT(5)` 转发 + 扩展参数 |
| 命令注册 trampoline | `0x2F00` | 注册 boot / fetch: / oem stg1 |
| oem stg1 executor | `0x2788` | STG1RUN 执行器 |

### 4.4 UEFI/EFI1 暂缓的 4 个冲突

1. UEFI 槽固定读工作槽 `@0x800000`，会覆盖延伸到 `0xA3AA80` 的 MT6991 LK 镜像。
2. `efi_mailbox_va = 0x8F000000` 与 `scp_aov_reserved`（`0x8F000000..0x8FE00000`）冲突。
3. `uefi_kernel_pa = 0x40000000` / `uefi_dtb_pa = 0x47C80000` 是旧移植默认值，未在 MT6991 验证。
4. `uefi_launch` 的 `mblock_alloc` 对齐要求与 MT6991 的 64 KiB 约束不一致。

因此当前 C 槽对 `.efi` 输入明确 fail-closed（`c-slot:efi-unsupported`），不要在当前 profile 上直接启用 UEFI 槽。

## 5. Profile 与参数化

`device.toml` 关键片段（MT6991）：

```toml
[features]
write_guard = true
slot_c      = true

[slot_c]
ui_ext_off      = 0x40   # SlotUiExt 位于 UiState+0x40
gd_frame_off    = -1
gd_bpp_off      = 0x10
gd_w_off        = 0x14
gd_h_off        = 0x18
log_use_hdr     = true
banner_top_pad  = 0x60   # 启动横幅避让摄像头挖孔：96 px

[layout]
slot_off         = 0xB00000
asset_off        = 0xB20000
policy_off       = 0xBF0000
expdb_ring_off   = 0x7C00000
expdb_ring_size  = 0x3FF000

[screen]
stride_align_px = 1

[log]
size_off  = 0x1C
start_off = 0x54
len_off   = 0x58

[bdev]
read_off       = 0x70
read_block_off = 0x78

[fastboot]
mblock_align    = 0x10000
defer_stage_map = true
```

主要代码分工：

| 模块 | 职责 |
|---|---|
| `core/mt6991_patches.py` | 生成全部镜像钩子/cave/补丁及静态 L1ApiExtV2 |
| `core/slot_c_build.py` | 按 profile 生成 C 槽编译定义（`SLOT_UI_VSCALE=1`、`SLOT_AB_UI=1`、`SLOT_RAMBOOT=1` 等） |
| `slot_c/src/slot_universal.c` | 事件分发与入口；`SLOT_RAMBOOT` 时接入 RAM 引导链 |
| `slot_c/include/slot_ramboot.h` | P5：mblock/vmm 暂存、延迟映射、AVB 尾、bdev/AvbOps 钩子 |
| `slot_c/include/abl_fbui.h` / `ambient_fbui.h` | Classic / Aurora UI、AOD、微动画、USB 状态栏、A/B 面板 |
| `core/bdevmap.py` / `fastbootcfg.py` / `fbstride.py` / `keymap.py` / `logmap.py` | 跨平台参数化 |
| `scripts/port_wizard.py` / `slot_ctl.py` | 构建、build-verify 与槽区安装（已识别 `slot_c`） |
| `verify/emu_mt6991_*.py` / `emu_fbui_remote.py` | 离线仿真与 run_all 门禁 |

PR 分支与 relock 分支的 profile 差异：PR 的 `[image].sha256` 与 claims 指向原厂 `db710b74…`，`forbidden_spans.json` 为原厂基线并显式列出 Orange/UFS 保留补丁；relock 的元数据指向 universal-patched `808d7311…`。两者生成器代码相同，PR 额外输出 4 条显式基线补丁。

## 6. 关键实现与踩坑记录

### 6.1 镜像侧：loader、门禁与写保护

- `drv_video_init` 挂钩（`0x3930`）进入 loader（`0xD9458`）：校验 POLICY / SLTX，分配 2 MiB 对齐 arena + 64 KiB RW 并映射，失配时回放原厂流程。
- pre-notify gate（`0x130EC` → `0xD9800`）：AEE/WDT reason 4 + `ram_console` 证据时转 fastboot；否则校验 POLICY CRC32，消耗一次性 `boot_ticket` 或按 `AUTO_BOOT` 放行；放行前发 `EVT_BOOT_BANNER(4)`。
- 写保护使用共享可写检查 `0xD048`，`0xD04C` 跳到 guard（`0x1C10`）：`preloader*` 依据 POLICY bit9，兜底槽依据 bit8；任何 POLICY 读取/CRC/魔数错误都 fail-closed。
- 独立 ticker 线程（`0xE748` 启动，入口 `0x1900`，`BTI C` + `event_wait`）每 **30 ms** 喂狗/轮询按键并调用 `EVT_FASTBOOT_TICK(3)`；`fastboot boot` 处理器会先置 pause 标志，失败时清除恢复。
- reboot/recovery 的 `set_nonrst2` 钩子触发 `EVT_ISSUE_TICKET(6)`；`mtk_halt` 使用 MT6991 stock ABI：正常重启/Recovery/Bootloader 为 `mtk_halt(1,7)`，关机为 `mtk_halt(2,8)`，boot mode 0/2/3。不要使用 `mtk_halt(1,0)`（会进入 BL33 crash / AEE 转储路径）。

### 6.2 P5 RAM `fastboot boot`（C 槽）

1. 镜区 `0x1A00` 的转发桩把 `(dl_base, dl_size, magic, reserved, ext*)` 传给 `EVT_FASTBOOT_BOOT`；`magic="FBA2"`，`ext` 指向 text cave `0xD9D44` 的静态 `L1ApiExtV2`（88 B，`LEX2`）。
2. C 槽校验 `ANDROID!` 与 `page_size` 后执行 `slot_rb_stage()`：
   - `mblock_alloc(alloc_size, align, limit=UINTPTR_MAX, 0, 0, "fb_boot")`；MT6991 要求 64 KiB 对齐，`alloc_size = align_up(stage_size + 0x1000, mblock_align)`。
   - `vmm_alloc_physical(kernel_aspace, ..., alloc_size, &raw_va, 12, stage_pa, 0, 0)`；`stage_va = raw_va + 0x1000`。
   - 复制 `dl_base` 到 `stage_va`、尾部补零到 `stage_size`；在 `stage_va-0x10` 写入 32 B miniheap 头，避免原厂 `free()` 崩溃。
   - 裸镜像合成最小 `AVB0` + `AvbHashDescriptor` + 64 B `AVBf` 尾；已有 `AVBf` 或 `dl_size > stage_size - 0x2000` 时不覆盖。
   - 重定向 `boot` / `boot_a` / `boot_b` 的 bdev `read/read_block`（`+0x70/+0x78`）与 `AvbOps+0x20` 的 `get_preloaded_partition`。
   - `defer_stage_map=true` 时调用 `vmm_free_region(kernel_aspace, raw_va)` 并清空 `stage_va`，由 bdev/AVB 钩子首次使用时按需重映射（状态写入 `arena+0x200100`）。
3. 成功返回 1，镜区发送 `OKAY`，等待约 100 ms 后调用原厂 `state=4` 并尾跳 `notify_boot_linux`；失败则恢复 ticker 并 `FAIL bad`。
4. 与 Python Z8 路线的差异：C 槽用 `L1ApiExtV2` 从镜区获取平台原语，且 MT6991 无 UEFI 固件；`.efi` 明确失败闭合。

MT6991 真机踩过的坑（当前均已修复/保留）：

- BTI：直接 `blr` 进入的入口需要 `BTI C` 落点（转发桩/线程入口等）。
- `mblock_alloc` 的大小与对齐必须是 64 KiB 倍数；`limit` 必须传 64 位全 1，32 位 `~0u` 可能限制分配。
- AVB 堆被 96 MiB 暂存 VA 占用导致 `ASSERT g_boot_info.hdr_loaded`：必须在暂存后释放 VA 并按需重映射。
- CCCI/modem 提前初始化（`0xAF68`）与后续 `boot_linux_fdt` 重复占用 512 MiB：把该 `bl ccci_init` 改成 `mov w0,#0`。
- **新增镜像补丁必须重新生成 profile 的 `[[patch]]` 段**：仓库本地脚本 `out/mt6991/regen_profile_patches.py` 会基于 `lk_acc5u_stock.img` 重建；否则 `build-verify` 只会更新同名补丁，新增补丁不会写入镜像（曾表现为 `c-slot:bad-ext`）。

### 6.3 L3：C 槽 UI

- Classic ABL 与 Deep Space Aurora 共用 `slot_c` 源码；`pro` 构建带 `SLOT_FORCE_CLASSIC=1`，体积显著更小。
- `SLOT_UI_VSCALE=1` 按 1272x2800 缩放；`SLOT_BANNER_TOP_PAD`（profile `banner_top_pad=0x60`）把锁徽标/模式 pill 下移避开中置挖孔；`SLOT_AB_UI=1` 启用 `misc@0x800` 的 BCAB 动态 `tries/7` 与 A/B 切换；`SLOT_RAMBOOT=1` 只对 MT6991 profile 启用。
- P4 的 A/B “重置重试次数 / 切换活动槽位”通过工具页确认框执行，写入 `misc@0x800` 并重算 CRC；主界面/工具页/崩溃页显示真实值。
- **首次绘制兜底**：MT6991 的部分启动路径不会执行到 `EVT_FASTBOOT_LOGO`；Aurora 原本依靠 tick 的资产懒加载路径完成首次绘制，而 `SLOT_FORCE_CLASSIC` 的 `pro` 构建没有该兜底，导致启动后 `ui->drawn & 0xF == 0`、整屏为空，按音量键只重绘模式横幅。现已统一在 `amb_on_fastboot_tick()` 中检测 `drawn` 模式位为 0 时调用一次 `amb_on_fastboot_logo()` 完成整屏首次绘制；`EVT_FASTBOOT_LOGO` 正常执行时不会重复绘制。该修复已通过 pro 热更新在真机确认。
- 构建产物（当前）：ambient SLTX `62,684 B`，pro SLTX `26,836 B`，AMBA v2 `563,876 B`；ambient 距 64 KiB 上限仍有余量。
- C 槽 footer 已对齐上游版本化归因：`Designed by MengWanYu` 固定为项目作者，profile `[device].maintainer`（由 `core/slot_c_build.py` 注入 `ABL_VERSION_LINE` / `ABL_BUILT_BY` / `AMB_SIG_TAIL`，未填写回退 `MengWanYu`）只出现在 `Built by <maintainer>.`；Classic 显示版本行 + Designed-by + 维护者，Aurora 显示版本/maintainer 尾部。
- **双 RAM boot 路径**：上游 `fb_boot.h`（`LK_FORGE_FB_BOOT_SYMS`）用于 Z8 等 profile 全量符号路径；MT6991 保留 `slot_ramboot.h` + `L1ApiExtV2` 路径（bdev 偏移 `0x70/0x78`、mblock 对齐 `0x10000`、deferred map），因为上游 `fb_boot.h` 当前硬编码 Z8 的 `0x68/0x70` 与 `0x1000`。
- 上游 2.5.2 的 `slot_c` 编译缓存必须把 `extra_defines` 纳入 key（本分支已修），否则 `pro` 会复用 `ambient` 的缓存产物。

### 6.4 `fastboot fetch` / expdb / 远程诊断

- `fetch:` 注册名必须带冒号；handler（`0xD99F4`）使用严格 `0x` 十六进制解析，按 `DATA%08x`、每块 ≤ `0x8000` 发送；`max-fetch-size = 8000` 由 `0xB050` 钩子发布。
- getvar 入口 `0xB7AC` 保留 `BTI C`，`0xB7B0` 跳到 `0x1B30` 支持任意 `partition-size:<name>`；未匹配时回原厂 `0xB7B4`。
- MT6991 expdb 为 128 MiB：ring `0x7C00000..0x7FFF000`，header `0x7FFF000`，64 B 页数 `0xFFC0`，最高页 `0xFFBF`；`scripts/diag_expdb.py --layout auto|mt6991` 解析。
- `oem stg1 remote <hex>` 经 `EVT_REMOTE_CMD(7)`：`0x1` PING、`0x2` AB 重置、`0x3` STATUS、`0x4` UI_STATE、`>=0x100` expdb 分页。当前 C 槽始终提供该事件；`0x2` 与 UI 工具页路径共用 BCAB 校验逻辑。

## 7. 构建、安装与验证命令

```bash
# 离线回归（推荐按需选择，避免每次全量）
out/.venv/bin/python verify/run_all.py --device mt6991 --jobs 4
out/.venv/bin/python verify/run_all.py --fast --jobs 4
out/.venv/bin/python verify/run_all.py --only EMU_MT6991_LOADER,EMU_MT6991_FETCH,EMU_MT6991_SLOT_C --jobs 3

# 构建验证（PR 分支使用原厂 stock 基线）
out/.venv/bin/python scripts/port_wizard.py build-verify \
  --device oneplus/ace-5-ultra --fw plc110-16.0.8.300 \
  --stock out/mt6991/base/lk_acc5u_stock.img --allow-skip G5

# relock 本地分支使用旧 universal-patched 基线
out/.venv/bin/python scripts/port_wizard.py build-verify \
  --device oneplus/ace-5-ultra --fw plc110-16.0.8.300 \
  --stock out/mt6991/base/lk_acc5u_universal.img --allow-skip G5

# 槽区热安装（成功后需重启 bootloader 才生效）
out/.venv/bin/python scripts/slot_ctl.py --serial <SN> \
  --profile profiles/devices/oneplus/ace-5-ultra/fw/plc110-16.0.8.300.toml \
  install-fbui --style ambient

# 真机（只写工作槽 lk_a；禁止 fastbootd / --disable-verification）
fastboot -s <SN> flash lk_a out/oneplus/ace-5-ultra/plc110-16.0.8.300/lk_a_aurora.img
fastboot -s <SN> reboot-bootloader
fastboot -s <SN> boot /path/to/boot.img
```

本轮 PR 分支验证结果：`verify/run_all.py` 18/19 PASS，0 FAIL，1 SKIP（EMU_V24，缺本地原厂镜像）；`build-verify` PASS；`EMU_MT6991_LOADER`、`EMU_MT6991_FETCH`、`EMU_FBUI_REMOTE`、`EMU_MT6991_SLOT_C` 均 PASS。

## 8. 真机验证记录（摘要）

| 场景 | 条件/命令 | 结果 |
|---|---|---|
| P5 RAM boot | `fastboot boot boot_a.img`（64 MiB） | `C-SLOT:FBBOOT_OK`，主机 `OKAY`；只写 `lk_a` |
| C 槽 UI | Aurora / Classic 1272x2800 真机 | 主题、按键、A/B 重试、横幅、重启/关机均正常 |
| A/B 重试重置 / 槽位切换 | 工具页确认框 | 写入 `misc@0x800` 后计数/槽位生效（以真机观察为准） |
| Classic/pro 首次绘制 | 热更新 pro 后重启 | 完整 Classic 菜单直接显示（无需按音量键） |
| fetch / expdb / remote | 先前 MT6991 镜像 | 见历史记录；当前镜像补丁保留 |

PR 原厂 stock 基线镜像的整机回归尚未完成；上表 P5/UI 证据来自 relock 基线镜像。

## 9. 风险与约束

- 红线：只写工作槽 `lk_a`；永不写 `lk_b` 与 `preloader`；禁止 `fastbootd` 与 `--disable-verification`；测试前清 `expdb`，异常先取证再重刷。
- 伪回锁分支（`feat/mt6991-slot-c-relock`）仅用于本地/需要旧锁状态的场景；PR 分支不伪装锁状态，避免 A/B 槽锁状态不一致造成 TEE 数据不可读。
- 不要把“工具不写 lk_b”当作唯一防线：刷机前确认 profile、POLICY 与目标分区。
- UEFI/EFI1 在缺固件与地址布局解决前不得直接切换；`.efi` 会 fail-closed。
- `slot_c` 的 C 槽 RAM 引导依赖镜区传入的 `L1ApiExtV2`；只更新 SLTX 而保留旧镜区时会退化为 `memalign` 最简路径（MT6991 上不能完成完整 RAM boot）。
- **A/B 重试复位语义**：写入的是 `slot_metadata.tries_remaining`（3 bit，上限 7），即恢复启动尝试预算到 `7`，不是写成 1；设备成功态日志出现 `ab_retry: 1` 是当前值，不是复位目标。
- **整刷与热更新不是同一状态**：`slot_ctl install-fbui` 只写 SLTX（ambient 另写 AMBA），不改 mirror、POLICY，也不会清除旧 SLTX 尾部；设备上的 POLICY 也可能被 UI 改到 `0x3FF`（`AUTO_BOOT`/`DEBUG_LOG`）等。做异常对照时必须固定 mirror / POLICY / AMBA，并记录回读状态，不能拿旧完整镜像的结果直接推断热更新路径。

## 10. 复现/移植 Checklist

- [ ] 记录原厂 `lk.img` SHA-256（PR：`db710b74…`；relock：`808d7311…`），确认 profile/claims/forbidden_spans 一致。
- [ ] 确认 alias（`0xFFFF000090700000`）、工作槽布局与 `lk_dtbo` 区间；确认 `[bdev] +0x70/+0x78`、stride、日志头、按键与 mblock 64 KiB 对齐。
- [ ] 新增/修改镜像入口后按地址排序并补齐空间断言；如果新增补丁，重新生成 profile 的 `[[patch]]` 段。
- [ ] 修改 `core/mt6991_patches.py` 后跑 `verify/emu_mt6991_loader.py` 与 `build-verify`，确认 `expect_bytes`/基线断言（PR 下保留 Orange/UFS、伪回锁未触碰）。
- [ ] P5 改动后跑 `verify/emu_mt6991_slot_c.py`（ambient + pro），并在真机上验证 `fastboot boot` 返回 `C-SLOT:FBBOOT_OK`。
- [ ] 修改 `slot_c`/缓存相关代码时注意 `compile_arch` 缓存 key 必须包含 `extra_defines`；复测 `pro` 与 `ambient` 产物大小。
- [ ] 真机前清 `expdb`，只写 `lk_a`，刷后 `reboot-bootloader`；异常用 `diag_expdb.py` 取证。
- [ ] 持续项：AEE/WDT 主动触发真机复验；UEFI 固件与 mailbox 消费者就绪后再启用 `.efi`。
