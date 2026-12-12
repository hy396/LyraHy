# -*- coding: utf-8 -*-
"""
从 UE 的编译中间产物（.rsp 文件）生成 VSCode 的 C++ 智能提示配置。

原理说明：
    UE 每次编译 C++ 时，会在下面这个目录留下痕迹：
        Intermediate/Build/Win64/x64/UnrealEditor/Development/<模块名>/
    里面每个 <源文件>.obj.rsp 就是该文件当时的完整编译命令行，
    而它又引用了 <模块名>.Shared.rsp，后者包含所有头文件搜索路径（/I）
    和预处理宏（/D）。

    本脚本把这些 rsp 展开，转成 VSCode C/C++ 扩展认识的
    c_cpp_properties.json，这样打开工作区就有补全、跳转、报错提示了。

用法：
    python Tools/generate_intellisense.py

什么时候需要重跑：
    - 新增了 C++ 模块或插件（编译过一次之后）
    - 换了引擎路径或引擎版本
    - 在 .uproject 里启用/禁用了插件（会改变头文件路径）
"""

import json
import os
import re
import sys
from pathlib import Path

# ==================== 配置区（路径变了改这里） ====================

# 项目根目录
PROJECT_DIR = Path(r"D:/Unreal Projects/LyraHy")

# 引擎根目录（注意不是 Engine 子目录）
ENGINE_ROOT = Path(r"D:/UE_5.8")
ENGINE_DIR = ENGINE_ROOT / "Engine"

# rsp 里相对路径的基准目录（UBT 编译时的工作目录）
BASE_DIR = ENGINE_DIR / "Source"

# 编译器（MSVC cl.exe）。换 VS 版本后改这里。
CL_EXE = Path(r"D:/cpp/VC/Tools/MSVC/14.44.35207/bin/Hostx64/x64/cl.exe")

# UE 编译产物的平台路径
BUILD_PLATFORM = "Win64/x64/UnrealEditor/Development"

# 主模块名：生成配置时以它的宏定义为准（项目代码主体都在这个模块里）
PRIMARY_MODULE = "LyraGame"

# 输出位置：C/C++ 扩展会到每个工作区文件夹下的 .vscode 里找这个文件
OUTPUT_DIR = PROJECT_DIR / "Source" / ".vscode"

# ==================== 以下不用改 ====================

BUILD_ROOT = PROJECT_DIR / "Intermediate" / "Build" / BUILD_PLATFORM

# 这些参数对智能提示有用，保留
KEEP_FLAGS = ("/std:", "/Zc:", "/permissive", "/utf-8", "/GR", "/EH", "/fp:", "/arch:")


def tokenize(line: str):
    """把一行命令行拆成参数列表，正确处理带引号的路径（路径里有空格）。"""
    # 匹配被双引号包住的整段，或者连续的非空白字符
    raw = re.findall(r'"[^"]*"|\S+', line)
    return [t.strip('"') for t in raw]


def parse_rsp(rsp_path: Path):
    """
    递归读取一个 rsp 文件，返回展开后的参数列表。
    rsp 里可以用 @"xxx.rsp" 引用另一个 rsp（UE 就这么干的）。
    """
    args = []
    if not rsp_path.exists():
        return args

    with open(rsp_path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue

            # 嵌套引用：@"其他文件.rsp"
            if line.startswith("@"):
                nested = line[1:].strip().strip('"')
                nested_path = Path(nested)
                if not nested_path.is_absolute():
                    nested_path = rsp_path.parent / nested_path
                args.extend(parse_rsp(nested_path))
                continue

            args.extend(tokenize(line))

    return args


def to_abs_path(raw: str) -> str:
    """
    把 rsp 里的路径还原成绝对路径。

    依据（引擎源码，不是猜的）：
        Engine/Source/Programs/UnrealBuildTool/ToolChain/UEToolChain.cs
        第 50 行 NormalizeCommandLinePath()：

            if (Reference.IsUnderDirectory(Unreal.RootDirectory))
            {
                path = Reference.MakeRelativeTo(Unreal.EngineSourceDirectory);
            }

    也就是说 UBT 写 rsp 时的规则只有两条：
        1. 路径在「引擎根目录」之下  -> 写成相对 Engine/Source 的相对路径
        2. 路径不在引擎之下（比如项目自己的） -> 原样保留绝对路径

    于是还原时反过来做：
        绝对路径  -> 直接用
        相对路径  -> 拼到 Engine/Source 上

    实测对照：
        Runtime/Core/Public        -> D:/UE_5.8/Engine/Source/Runtime/Core/Public
        ../Intermediate/Build/...  -> D:/UE_5.8/Engine/Intermediate/Build/...
        Developer/SourceControl/.. -> D:/UE_5.8/Engine/Source/Developer/...
        "."                        -> D:/UE_5.8/Engine/Source
    """
    p = raw.strip()
    if not p:
        return ""

    pp = Path(p)

    # 规则 2 的产物：项目自己的路径，UBT 没做相对化
    if pp.is_absolute():
        return pp.as_posix()

    # 规则 1 的产物：相对 Engine/Source
    full = BASE_DIR / pp
    try:
        full = full.resolve()
    except OSError:
        full = Path(os.path.normpath(str(full)))

    return full.as_posix()


def classify(args):
    """
    把编译参数分成四类：
        includes  头文件搜索路径
        defines   预处理宏
        flags     编译器开关（语言标准等）
        forced    /FI 强制包含的头文件
    """
    includes, defines, flags, forced = [], [], [], []

    i = 0
    n = len(args)
    while i < n:
        a = args[i]

        # /I "路径"  或  /external:I "路径"
        if a in ("/I", "-I") or a.lower() in ("/external:i", "-isystem"):
            if i + 1 < n:
                includes.append(args[i + 1])
                i += 2
                continue

        # /FI "路径"（强制包含）
        elif a in ("/FI", "-include"):
            if i + 1 < n:
                forced.append(args[i + 1])
                i += 2
                continue

        # /D宏名=值（可能连在一起，也可能分开写）
        elif a.startswith("/D") and len(a) > 2:
            defines.append(a[2:])
        elif a == "/D":
            if i + 1 < n:
                defines.append(args[i + 1])
                i += 2
                continue

        # 语言标准之类的开关
        elif a.startswith(KEEP_FLAGS):
            flags.append(a)

        i += 1

    return includes, defines, flags, forced


def collect_module(module_name: str):
    """读取某个模块的 Shared.rsp，返回整理好的配置。"""
    shared = BUILD_ROOT / module_name / f"{module_name}.Shared.rsp"
    if not shared.exists():
        print(f"  [跳过] 找不到 {module_name}.Shared.rsp")
        return None

    args = parse_rsp(shared)
    includes, defines, flags, forced = classify(args)

    # 去重，保持顺序
    includes = list(dict.fromkeys(to_abs_path(p) for p in includes if p))
    defines = list(dict.fromkeys(defines))

    return {
        "module": module_name,
        "includes": includes,
        "defines": defines,
        "flags": list(dict.fromkeys(flags)),
        "forced": [to_abs_path(p) for p in forced if p],
    }


def find_definitions_headers():
    """
    找出 UE 生成的宏定义头文件。
    这些文件里有 WITH_EDITOR、UE_EDITOR 之类的宏，
    没有它们 IntelliSense 会把大量 UE 代码标红。

    注意：同一目录下可能有多个变体（比如 NonOpt、ValApi 等），
    必须挑出和当前编译配置真正对应的那个，否则宏会互相打架。
    """
    result = []

    # 共享定义（包含平台、构建类型等基础宏）
    shared_dir = PROJECT_DIR / "Intermediate/Build/Win64/x64/LyraEditor/Development/UnrealEd"
    if shared_dir.exists():
        candidates = sorted(shared_dir.glob("SharedDefinitions.UnrealEd*.h"))

        # 优先：Project.ValApi.ValExpApi（当前编译实际用的），排除 NonOpt 变体
        preferred = [
            c for c in candidates
            if "Project.ValApi.ValExpApi" in c.name and "NonOpt" not in c.name
        ]
        if not preferred:
            # 退而求其次：任何带 ValApi.ValExpApi 的
            preferred = [c for c in candidates if "ValApi.ValExpApi" in c.name]
        if not preferred:
            preferred = candidates

        if preferred:
            result.append(preferred[0].as_posix())

    # 只强制包含主模块自己的 Definitions。
    # 不能把 LyraEditor 的也加进来——两个头都会 #define UE_MODULE_NAME，
    # 同时包含会让后者覆盖前者，导致导出宏解析错乱。
    h = BUILD_ROOT / PRIMARY_MODULE / f"Definitions.{PRIMARY_MODULE}.h"
    if h.exists():
        result.append(h.as_posix())

    return result


def build_config():
    """生成完整的 c_cpp_properties.json 内容。"""
    print(f"项目目录: {PROJECT_DIR}")
    print(f"引擎目录: {ENGINE_DIR}")
    print(f"编译产物: {BUILD_ROOT}")
    print()

    if not BUILD_ROOT.exists():
        print("错误: 找不到编译中间产物目录。")
        print("      请先在编辑器里编译一次 C++ 代码，或者用 VS 编译一次项目。")
        sys.exit(1)

    # 找到所有编译过的模块
    modules = sorted(
        d.name for d in BUILD_ROOT.iterdir()
        if d.is_dir() and (d / f"{d.name}.Shared.rsp").exists()
    )
    print(f"发现 {len(modules)} 个已编译模块: {', '.join(modules)}")

    configs = {}
    for m in modules:
        print(f"  解析 {m} ...")
        cfg = collect_module(m)
        if cfg:
            configs[m] = cfg
            print(f"    {len(cfg['includes'])} 条头文件路径, {len(cfg['defines'])} 个宏")

    if not configs:
        print("错误: 没有解析出任何模块配置。")
        sys.exit(1)

    # 以主模块为准，但把所有模块的头文件路径并进来
    # （LyraEditor 之类的辅助模块也要能正常跳转）
    primary = configs.get(PRIMARY_MODULE) or list(configs.values())[0]

    all_includes = []
    for cfg in configs.values():
        all_includes.extend(cfg["includes"])
    all_includes = list(dict.fromkeys(all_includes))

    # 补上项目自己的源码目录，保证项目内的头文件能互相找到
    for extra in (
        PROJECT_DIR / "Source",
        PROJECT_DIR / "Source/LyraGame",
        PROJECT_DIR / "Source/LyraEditor",
    ):
        if extra.exists():
            all_includes.insert(0, extra.as_posix())

    # 补上宏定义头所在目录（Definitions 头里 #include 了共享定义）
    for h in find_definitions_headers():
        d = Path(h).parent.as_posix()
        if d not in all_includes:
            all_includes.insert(0, d)

    forced = find_definitions_headers()
    print()
    print(f"强制包含的宏定义头: {len(forced)} 个")
    for f in forced:
        print(f"  {f}")

    compiler = CL_EXE.as_posix()
    if not CL_EXE.exists():
        print()
        print(f"警告: 找不到编译器 {compiler}")
        print("      智能提示仍可用，但系统头文件（windows.h 等）可能解析不了。")
        print("      请把脚本里的 CL_EXE 改成你实际的 cl.exe 路径。")

    config = {
        "name": "LyraHy-Editor-Win64-Development",
        "includePath": all_includes,
        "defines": primary["defines"],
        "forcedInclude": forced,
        "compilerPath": compiler,
        "cStandard": "c17",
        "cppStandard": "c++20",
        "intelliSenseMode": "windows-msvc-x64",
        "browse": {
            "path": [
                "${workspaceFolder}",
                (PROJECT_DIR / "Source").as_posix(),
            ],
            "limitSymbolsToIncludedHeaders": True,
        },
    }

    return {
        "version": 4,
        "configurations": [config],
    }


def main():
    result = build_config()

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_file = OUTPUT_DIR / "c_cpp_properties.json"

    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(result, f, indent="\t", ensure_ascii=False)

    cfg = result["configurations"][0]
    print()
    print("=" * 60)
    print(f"已生成: {out_file}")
    print(f"  头文件路径: {len(cfg['includePath'])} 条")
    print(f"  预处理宏  : {len(cfg['defines'])} 个")
    print(f"  强制包含  : {len(cfg['forcedInclude'])} 个")
    print("=" * 60)
    print()
    print("接下来：用 VSCode 打开 LyraHy_Coding.code-workspace 即可。")
    print("首次打开会解析几分钟，之后有补全和跳转。")


if __name__ == "__main__":
    main()
