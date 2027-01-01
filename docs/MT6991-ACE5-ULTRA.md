# OnePlus Ace 5 Ultra（MT6991 / PLC110）移植现状、难点与待办

> 现行设备状态文档，只记录**此刻为真**的内容；后续变化请直接改写本文件，不追加日期日记。
> 本文不包含设备序列号、本机绝对路径或原厂镜像本体；镜像哈希均由当前产物现算。

## 1. 设备、基线与约束

| 项 | 值 |
|---|---|
| 设备 | OnePlus Ace 5 Ultra（PLC110） |
| SoC | MediaTek MT6991（ARM64） |
| 当前固件 | ColorOS 16.0.8.300（CN01），profile 固件 ID：`plc110-16.0.8.300` |
| 工作槽 / 兜底槽 | `lk_a` / `lk_b` |
| 已适配 profile | `profiles/devices/oneplus/ace-5-ultra/fw/plc110-16.0.8.300.toml` |
| 补丁数 | 27 条（全部为 profile 声明的 `[[patch]]`） |
| 基线镜像 | `out/mt6991/base/lk_acc5u_universal.img`，10,727,424 B，SHA-256 `808d7311c0c6e3b4b9174c90ad255d42dd309ebae0062096863de5a9b9d7eb8c`（本地文件，不入库） |

**基线不是原厂裸 LK**：它已包含 `lk-universal-patch.py` 的 9 处伪回锁定/安全/UFS 写保护补丁，记录在 `profiles/devices/oneplus/ace-5-ultra/fw/forbidden_spans.json`（`lock_state_check`、`global_state_read`、`orange_skip`、`rpmb_state_read`、`csel_force`、`state_write_stub`、`ufs_swp_gate_1/2`、`bl2_security_check`）。Forge 补丁不得覆盖这些区间。这些补丁不改变 fastboot 的 `product` 变量。

红线：永不写 `lk_b` 与 `preloader`；禁止 fastbootd；禁止 `--disable-verification`；只操作工作槽 `lk_a`；修改前给出流程图并等待确认。

## 2. 当前状态

### 2.1 已真机验证

- 早期引导接管、SLTX 槽区加载、POLICY/boot ticket 门禁、开机菜单与按键、Boot Config 持久化。
- **RAM `fastboot boot` 完整走通并进入 Android**：暂存 → AVB → 解压 kernel → 加载 SCP/APU/DPM → CCCI/modem 上电 → 跳转内核；全程只写 `lk_a`，未写 `boot_a`/`boot_b`。
- `fastboot fetch boot_a` 成功；`getvar:max-fetch-size` 返回 `8000`（用于验证的镜像：`c7a6036c…`/`826b238a…` 一系，已含注册名冒号修复与 download buffer 复用，撤掉 `system → expdb` 别名后复验正常）。
- `fastboot oem dump_pllk_log` 可用（上游 `scripts/forge_remote.py pllk-log` 即用此命令）。

### 2.2 仅离线验证 / 待刷机确认

- 极光主题设备名解析：已修改 `amb_resolve_device_model()` 忽略 MTK 平台式 `product`（如 `k6991v1_64`），回退显示 profile 的 `OnePlus Ace 5 Ultra (PLC110)`；离线仿真 `emu_fbui_ambient.py` PASS，**尚未刷机确认显示效果**。
- 独立 ticker 线程：在 `usb_init` 的 `0xE748` 调用点一次性创建 LK 线程（`thread_create`/`thread_resume`，50 ms `event_wait` 私有事件循环），线程入口 `0x1900`（首条为 `BTI C`，间接分支要求）直接调用共享 tick dispatcher；事件结构、started 与 pause 标志放在尾部数据零区 `0x1B5D74..0x1B5DC0`（可写、NX），不再依赖 USB recv 路径（旧 `0xE534`/`0xE4D4` 钩子已还原为原厂指令）。`EVT_FASTBOOT_BOOT` 入口会置 pause 标志暂停 ticker，避免与启动链路并发；boot 分发被拒绝时清 pause 恢复 ticker。`fastboot boot` 分发器移到 `.text` `0x1A00`：成功路径强制状态=1，直接用 raw USB send 发送 `OKAY`（不再依赖原厂 `cmd_continue` 的 `okay()`），等待 100 ms 后调用原厂 `state=4` 与 `notify_boot_linux` 入口。`cmd_continue` 的 `0xBAD4` 仍保留 100 ms 延时钩子（兼容其他 continue 路径）。仅离线仿真通过，尚未上机复验。
- 通用 `partition-size:<任意分区>` getvar：在 getvar 命令处理器入口 `0xB7AC` 保留 `BTI C` 落点（间接调用要求），`0xB7B0` 改为跳转新入口 `.text` `0x1B30`；匹配 `partition-size:<name>` 时用 `bio_open`/`bio_close` 读取 `bdev+0x20` 大小并以 `%llx` 回 `OKAY<hex>`，未匹配或打开失败时恢复现场、补回被替换的原厂 `sub sp,sp,#0x60` 后跳回 `0xB7B4`（原行为不变）。使 `fastboot fetch expdb` 可通过主机侧的 `partition-size` 查询（expdb 大小 `0x8000000`）；仅离线仿真通过，尚未上机复验。
- 最新 `lk_a_menu_ambient.img`（`9e482fc2…`）尚未上机复验；刷入前请以真机结果为准。
- `verify/emu_mt6991_loader.py`、`verify/emu_mt6991_fetch.py` 均 PASS；`verify/run_all.py` 12/12 PASS（1 SKIP EMU_V24）；`build-verify` PASS，P3 24 条补丁回读一致。

### 2.3 尚未完成或尚未完成验证

- **写保护 Block 3A 未移植**：profile 仍为 `write_guard = false`；MT6991 补丁集没有 guard helper/body/hook；`L1ApiTable` 的 `CAP_WRITE_GUARD` 为 0（菜单隐藏 `FALLBACK_RO`/`PRELOADER_RO` 两行）。目前不写 `lk_b`/`preloader` 依赖纪律，设备端没有强制拦截。
- **UEFI / `.efi` 路径未闭环**：缺 MT6991 UEFI 固件（本机无 EDK2 树/MT6991 UEFI 镜像，EFI1 mailbox 消费者在 UEFI BDS 侧）。现有 4 个适配冲突：
  1. UEFI 槽固定读工作槽 `@0x800000`，但 MT6991 LK 镜像延伸到 `0xA3AA80`，会覆盖 LK 镜像；
  2. `efi_mailbox_va = 0x8F000000` 撞 `scp_aov_reserved`（`0x8F000000..0x8FE00000`）；
  3. `uefi_kernel_pa = 0x40000000` / `uefi_dtb_pa = 0x47C80000` 是 MT6896 移植默认值，未验证；
  4. `uefi_launch` 的 `mblock_alloc` 对齐为 `0x1000`，MT6991 要求 64 KiB 对齐。
- **`oem stg1` 未移植**：MT6991 LK 无 `oem stg1`，槽区/菜单只能通过 `fastboot flash lk_a` 整镜像更新，无法热替换 SLTX。
- **expdb 完整取证未适配**：`scripts/diag_expdb.py` 仍依赖 Z8 私有 fetch 工具 + `0x7E00000/2MiB` 布局，不适用于 MT6991 的 128 MiB（`0x8000000`）expdb；`fastboot fetch expdb` 的设备端 getvar 支持已补齐（待上机验证），整段 expdb 仍需靠 `fetch` 拉取后重写解析布局（当前日志概览仍走 `fastboot oem dump_pllk_log` 或 MTKFlasher 深刷）。
- **文档/claims 收尾未做**：`plc110-16.0.8.300.claims.json` 的 `coordinate` 仍是模板值 `0xFFFF000080000000`（应为 `0xFFFF000090700000`）、`firmware` 为 `cos15-v1`；README 的“一键 expdb 抓取”对 MT6991 尚不成立；是否将两份 MT6991 仿真接入 `run_all.py` 待决定。
- **cave 空间**：文本尾 cave `0xD9458..0xDA000` 仍为满；tick dispatcher、ticker 线程、`fastboot boot` 分发器与 getvar 入口使用 `.text` 零填充区 `0x1788..~0x1C09`（`exec_verified=true`，RX）；私有 event 结构、started 与 pause 标志使用尾部数据零区 `0x1B5D74..0x1B5DC0`（可写、NX）。payload 尾部数据零区 `0x1B5D74` 已实测 NX（`0xFFFF0000908B5D74` Permission fault），不能放代码。
- **Git/交付**：分支 `feat/mt6991-ace5-ultra` 已推送至 `fork`（至 `09563c0`）；通用 getvar 提交尚未 push；未开 PR / 合并 `main`。

## 3. 移植难点与关键修复

### 3.1 基线与地址模型

- MT6991 的 alias 基址是 `0xFFFF000090700000`（不是 Z8 的 `0xFFFF000080000000`）；`symbol_map()` 中 `kind = "imm"` 必须按绝对常量处理，不能再与 alias 相或。
- LK 容器结束于 `0xA3AA80`，默认槽位（`0x700000/0x7F0000`）会撞 `lk_dtbo`，因此布局改为：
  - SLTX `slot_off = 0xB00000`；AMBA 资源 `asset_off = 0xB20000`；POLICY `policy_off = 0xBF0000`。
- 文本尾 zero cave 固定在 `0xD9458..0xDA000`，所有入口按地址顺序紧排并断言；新增代码前必须先算空间。

### 3.2 参数化差异（已抽到 core 模块与 device.toml）

- bdev 读槽：MT6991 字节读 `+0x70`、块读 `+0x78`（Z8 为 `+0x68/+0x70`）→ `core/bdevmap.py`、`[bdev] read_off/read_block_off`。
- 帧缓冲 stride 紧排 → `core/fbstride.py`、`[screen] stride_align_px = 1`。
- 按键方案、PL_LOG_STORE 头偏移（size `+0x1C`、start `+0x54`、len `+0x58`）、槽位布局分别参数化到 `core/keymap.py`、`core/logmap.py`、`core/layout.py`。
- mblock 申请大小与对齐必须是 64 KiB 倍数 → `core/fastbootcfg.py`、`[fastboot] mblock_align = 0x10000`。

### 3.3 WDT 与 fastboot 长流程

- LK 默认 WDT 约 30 s，fastboot 空闲循环不喂狗；独立 ticker 线程每 50 ms 通过私有 `event_wait` 超时调用共享 dispatcher（喂 WDT、轮询电源键、发 `EVT_FASTBOOT_TICK`），不依赖 USB 主机/接收路径；boot 分发入口先把超时延长到 120 s（`WDT_EXTENDED_TICKS = 0x78`）。

### 3.4 RAM `fastboot boot` 多次失败后的关键修复

1. 转发/注册桩缺少 `BTI C` 落点 → handler 首条加入 `.word 0xD503245F`。
2. `mblock_alloc` 在 MT6991 拒绝非 64 KiB 对齐 → 暂存大小向上取整、对齐 `0x10000`（见 `core/fastbootcfg.py`）。
3. **AVB 堆 172 MiB 映射失败**：96 MiB 暂存 VA 占住 `kernel_aspace`，导致原厂 `vmm_alloc_physical` 失败并触发 `ASSERT g_boot_info.hdr_loaded`。修复：
   - 暂存/合成 AVB 后立刻 `vmm_free_region(kernel_aspace, raw_va)`，只保留 mblock 物理数据；
   - 把 `stage_pa`/`alloc_size` 存到 arena `+0x118/+0x120`，暂存 VA 清 0；
   - `ram_bdev_read` 与 `avb_get_preloaded_boot` 首次使用时按需重新映射（`core/fbui_pro_parts/fb_boot.py`，`defer_stage_map = true`）；
   - 新符号 `vmm_free_region = 0x84120`。
4. **CCCI/modem 512 MiB 重复初始化失败**：fastboot app 启动时先在 `bin@0xAF68` 调 `ccci_init(NULL, 0x63)` 占用 `md_mem_usage`，随后 `boot_linux_fdt` 再调 `ccci_init(FDT)` 时找不到连续 512 MiB（`mblock_alloc_range_no_lock:437 error cannot find a target`），打印 mblock 列表后复位。修复：把 `0xAF68` 的 `bl ccci_init` 改为 `mov w0, #0`，只在 `boot_linux_fdt` 初始化一次，与正常从存储启动一致。
5. 上述两项修复后，`fastboot boot` 才走通并进入 Android。

### 3.5 `fastboot fetch` 与 `oem dump_pllk_log`

- 原厂 MT6991 LK 没有 `fetch` 命令，也没有 `max-fetch-size` 变量：
  - 通过现有注册 trampoline 同时注册 `boot` 与 `fetch:`；**注册名必须带冒号**（`fetch:`），dispatch 传给 handler 的才是 `partition:0x…:0x…`。首次真机失败 `fetch:bad` 的原因就是注册成不带冒号的 `fetch`，参数以 `:` 开头。
  - handler 使用仓库已有的严格 `^0x[0-9a-fA-F]{1,16}$` 解析器；按 `DATA%08x` + `≤0x8000` 分块发送；使用 fastboot 已分配的 download buffer 作暂存（不再 `memalign`）；越界/坏参数/读失败均失败闭合；发送中途读失败会先用零补齐广告长度再 FAIL，避免主机 USB 卡死。
  - 在 fastboot 初始化发布 `max-download-size` 处挂钩，额外发布 `max-fetch-size = 8000`（值对十进制/十六进制解析都安全且不超过分块上限）。
  - `fetch expdb` 需要主机先查询 `getvar:partition-size:expdb`，而原厂动态 getvar 只为固定分区生成该变量；现已在 getvar 入口 `0xB7AC` 上加通用回退（`BTI C` + `0xB7B0` 跳转），任何 `partition-size:<name>` 都走 `bio_open` 取大小，未匹配/打开失败回原厂 body `0xB7B4`（原动态列表保持不变）。
- 上游的实时日志路径是 `scripts/forge_remote.py pllk-log` → `fastboot oem dump_pllk_log`；它会从 ram_console 描述符取当前 PL/LK 日志，按 20 字节 INFO 发回，只适合文本摘要，不是完整 expdb 分区。

### 3.6 主题设备名

- 极光主题 `amb_resolve_device_model()` 原本优先使用运行时 `getvar("product")`，而 LK 发布的是平台标识 `k6991v1_64`（`bin@0xDA160`，发布点 `bin@0xB044–0xB050`），因此显示成 `k6991v1_64`，profile 的 `OnePlus Ace 5 Ultra (PLC110)` 只是空值/unknown 时的兜底。
- 修复：`product` 若为 `k` 后接数字或 `mt...` 的平台式名称，则回退 profile model；真实 product 名仍优先。该修复与伪回锁定补丁无关。

## 4. 关键地址/常量（bin 偏移；VA = bin + `0xFFFF000090700000`，imm 除外）

| 名称 | 地址/值 | 说明 |
|---|---|---|
| `fastboot_register` | `0xA2EC` | 命令注册 |
| `okay` / `fail` / `info` | `0xA6D8` / `0xA698` / `0xA5E8` | fastboot 响应 |
| `fastboot send` | `0xE588` | 原始发送 |
| `fastboot_publish` | `0xA3C0` | 发布/新增变量 |
| `bio_open_label` / `bio_read` / `bio_close` | `0x84318` / `0x843AC` / `0x8429C` | 分区只读 |
| `mblock_alloc` | `0x177BC` | 需要 64 KiB 对齐 |
| `vmm_alloc_physical` / `vmm_free_region` | `0x83D54` / `0x84120` | 延迟暂存映射 |
| `kernel_aspace` | `0x908F9138` | LK 内核地址空间 |
| `avb_ops` / `va2pa` / `decompress_kernel` / `smc_stub` / `boot_jump` | `0x908A5A08` / `0x83624` / `0x108A8` / `0x129A0` / `0x1CBE8` | boot 链 |
| `smc_boot_fid` | `0xC2000115` | boot SMC |
| `ccci_init` / 提前调用点 | `0x2F7BC` / `0xAF68` | 已跳过提前初始化 |
| fastboot boot dispatch / 注册 trampoline | `0xD9924` / `0xD99A0` | 见 `core/mt6991_patches.py` 常量 |
| fetch handler / publish 入口 | `0xD99F4` / `0xD9FBC` | 均为 cave 入口 |
| `wdt_pet` / `wdt_setlen` / WDT base | `0x46C8C` / `0x46CAC` / `0xFFFF00001C010000` | 喂狗与超时 |
| cave 区间 | `0xD9458..0xDA000` | 仅剩约 4 B |

关键配置（`profiles/devices/oneplus/ace-5-ultra/device.toml`）：
`slot_off=0xB00000`、`asset_off=0xB20000`、`policy_off=0xBF0000`、`key_scheme="mt6991"`、`stride_align_px=1`、`[bdev] read_off=0x70 / read_block_off=0x78`、`[fastboot] mblock_align=0x10000 / defer_stage_map=true`、`write_guard=false`。

## 5. 当前产物与 SHA-256（`out/` 不入库）

| 文件 | 大小 | SHA-256 |
|---|---|---|
| `out/oneplus/ace-5-ultra/plc110-16.0.8.300/lk-forged.img` | 10,727,424 B | `4aef858217cab92796e672e88e121c977c1c0e5dc225a1d933550c05d0a650fd` |
| `out/oneplus/ace-5-ultra/plc110-16.0.8.300/lk_a_menu_ambient.img` | 16,777,216 B | `9e482fc2e8765737748789eae981e0e1ae2f2245c4e561ae05ff58a5e3932739` |
| `out/oneplus/ace-5-ultra/plc110-16.0.8.300/lk_a_menu_pro.img` | 16,777,216 B | `4a511ffb35ea4e4296233aaf7c6f0e97ff353e00457d85d67bd6f34ab0ca2523` |
| `out/oneplus/ace-5-ultra/plc110-16.0.8.300/lk_a_clean.img` | 16,777,216 B | `f8cda9c3c1a2af4f1ce4ed6fc4177f65c4d7dfa1db96feb1fb2a5c176d0f44cd` |
| `out/oneplus/ace-5-ultra/plc110-16.0.8.300/fbui_ambient.sltx` | 49,112 B | `784fcbc21ea0bc413246c4465503062b483bd5f6b299c88c6e028f47bdf6f3ca` |
| `out/oneplus/ace-5-ultra/plc110-16.0.8.300/fbui_pro.sltx` | 36,168 B | `ac62f875723a852eff470f26f22e50dfe916e203e02f083e55a59a0220907371` |

## 6. 常用验证与上机命令

```bash
# 修改 MT6991 补丁生成器后重建 profile 补丁段
out/.venv/bin/python out/mt6991/regen_profile_patches.py

# 离线仿真（依赖本地冻结基线 out/mt6991/base/lk_acc5u_universal.img）
out/.venv/bin/python verify/emu_mt6991_loader.py
out/.venv/bin/python verify/emu_mt6991_fetch.py
out/.venv/bin/python verify/emu_fbui_ambient.py
out/.venv/bin/python verify/run_all.py

# 构建验证（27 条补丁回读；G5 无 mtksign 时按约定 skip）
out/.venv/bin/python scripts/port_wizard.py build-verify \
  --device oneplus/ace-5-ultra --fw plc110-16.0.8.300 \
  --stock out/mt6991/base/lk_acc5u_universal.img --allow-skip G5

# 生成 16 MiB 菜单镜像
out/.venv/bin/python out/mt6991/make_menu_img.py
```

真机步骤（只写 `lk_a`，不写 `lk_b`/`preloader`，不用 fastbootd）：

```bash
fastboot flash lk_a out/oneplus/ace-5-ultra/plc110-16.0.8.300/lk_a_menu_ambient.img
fastboot reboot-bootloader
fastboot getvar max-fetch-size          # 期望 8000
fastboot fetch boot_a boot_a.img        # 只读回读验证
fastboot fetch expdb expdb.img          # MT6991 分区（128 MiB）；getvar 回退待上机验证
fastboot oem dump_pllk_log              # 实时 PLLK 日志（20 B/INFO）
# RAM 启动测试镜像（不写 boot_a/boot_b）
fastboot boot /path/to/boot_a.bin
```

注意：`expdb` 为 128 MiB 分区；测试前清 expdb 后必须再次 `reboot-bootloader` 才会重新初始化落盘。`oem dump_pllk_log` 只导出内存中的 PL/LK 日志缓冲区，不是完整 expdb。

## 7. 后续待办（按优先级）

1. 刷最新 `lk_a_menu_ambient.img`（`9e482fc2…`）上机：验证 `fastboot fetch boot_a` 与 `fastboot fetch expdb`（expdb 大小应为 `8000000` 十六进制），以及既有 boot/重连路径无回归。
2. 移植写保护 Block 3A（`write_guard=true`、`CAP_WRITE_GUARD`、MT6991 flash/erase hook + 仿真负控制）。
3. 适配 `scripts/diag_expdb.py` 的 MT6991 布局（expdb 128 MiB，ring `0x7C00000..0x7FFF000`、header `0x7FFF000`），去掉对 Z8 私有 fetch 工具的依赖。
4. 视需要移植 `oem stg1` 实现槽区热更新（当前只能整刷 `lk_a`）。
5. UEFI 前置：先解决槽位偏移、mailbox PA、UEFI kernel/dtb PA、mblock 对齐四项，并准备带 EFI1 mailbox 消费逻辑的 MT6991 UEFI 固件。
6. 文档/claims 收尾：修正 claims 的 `coordinate`/`firmware` 元数据；更新 README/PORTING 中 MT6991 的 expdb 与 UEFI 表述；清理过时注释；决定是否把 MT6991 仿真接入 `run_all.py`。
7. 跑最终 `verify/run_all.py` 后 push 分支、开 PR、出 3 行验货单，等人工确认后再合并 `main`。
