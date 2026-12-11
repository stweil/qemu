#!/usr/bin/env python3
#
# Copyright (C) 2020 Red Hat, Inc.
#
# SPDX-License-Identifier: GPL-2.0-or-later

import argparse
import glob
import os
import shutil
import subprocess

# -display sdl or -display gtk,gl=on require the ANGLE libraries.
angle_dll_files = [
    "libEGL.dll",
    "libEGL_vulkan_secondaries.dll",
    "libGLESv1_CM.dll",
    "libGLESv2.dll",
    "libGLESv2_vulkan_secondaries.dll",
    "libGLESv2_with_capture.dll",
    "libVkICD_mock_icd.dll",
    "libfeature_support.dll",
    "libvk_swiftshader.dll",
]


def signcode(path):
    cmd = os.environ.get("SIGNCODE")
    if not cmd:
        return
    subprocess.run([cmd, path])


def find_deps(exe_or_dll, search_path, analyzed_deps):
    deps = [exe_or_dll]
    output = subprocess.check_output(["objdump", "-p", exe_or_dll], text=True)
    output = output.split("\n")
    for line in output:
        if not line.lstrip().startswith("DLL Name: "):
            continue

        dep = line.split("DLL Name: ")[1].strip()
        if dep in analyzed_deps:
            continue

        dll = os.path.join(search_path, dep)
        if not os.path.exists(dll):
            # assume it's a Windows provided dll, skip it
            continue

        analyzed_deps.add(dep)

        # Special case: sdl2-compat loads SDL3.dll at runtime via LoadLibrary
        # which objdump doesn't detect. We need to explicitly check for it.
        if dep.upper() == "SDL2.DLL":
            sdl3_dll = os.path.join(search_path, "SDL3.dll")
            if os.path.exists(sdl3_dll) and "SDL3.dll" not in analyzed_deps:
                analyzed_deps.add("SDL3.dll")
                deps.append(sdl3_dll)

        # locate the dll dependencies recursively
        analyzed_deps, rdeps = find_deps(dll, search_path, analyzed_deps)
        deps.extend(rdeps)

    return analyzed_deps, deps


def main():
    parser = argparse.ArgumentParser(description="QEMU NSIS build helper.")
    parser.add_argument("outfile")
    parser.add_argument("prefix")
    parser.add_argument("srcdir")
    parser.add_argument("dlldir")
    parser.add_argument("cpu")
    parser.add_argument("nsisargs", nargs="*")
    args = parser.parse_args()

    # canonicalize the Windows native prefix path
    prefix = os.path.splitdrive(args.prefix)[1]
    destdir = os.getcwd()
    try:
        subprocess.run(["make", "install", "DESTDIR=" + destdir])
        with open(
            os.path.join(destdir + prefix, "system-emulations.nsh"), "w"
        ) as nsh, open(
            os.path.join(destdir + prefix, "system-mui-text.nsh"), "w"
        ) as muinsh:
            for exe in sorted(
                glob.glob(os.path.join(destdir + prefix, "qemu-system-*.exe"))
            ):
                exe = os.path.basename(exe)
                arch = exe[12:-4]
                nsh.write("""
                Section "{0}" Section_{0}
                SetOutPath "$INSTDIR"
                File "${{BINDIR}}\\{1}"
                SectionEnd
                """.format(arch, exe))
                if arch.endswith("w"):
                    desc = arch[:-1] + " emulation (GUI)."
                else:
                    desc = arch + " emulation."

                muinsh.write("""
                !insertmacro MUI_DESCRIPTION_TEXT ${{Section_{0}}} "{1}"
                """.format(arch, desc))

        search_path = args.dlldir
        print("Searching '%s' for the dependent dlls ..." % search_path)
        dlldir = destdir + prefix

        analyzed_deps = set()
        for dll in angle_dll_files:
            dep = os.path.join(search_path, dll)
            dllfile = os.path.join(dlldir, os.path.basename(dep))
            analyzed_deps, deps = find_deps(dep, search_path, analyzed_deps)
            deps = set(deps)
            # copy all dlls to the DLLDIR
            for dep in deps:
                dllfile = os.path.join(dlldir, os.path.basename(dep))
                print("Copying '%s' to '%s'" % (dep, dllfile))
                shutil.copy(dep, dllfile)

        for exe in glob.glob(os.path.join(destdir + prefix, "*.exe")):
            signcode(exe)

            # find all dll dependencies
            analyzed_deps, deps = find_deps(exe, search_path, analyzed_deps)
            deps = set(deps)
            deps.remove(exe)

            # copy all dlls to the DLLDIR
            for dep in deps:
                dllfile = os.path.join(dlldir, os.path.basename(dep))
                print("Copying '%s' to '%s'" % (dep, dllfile))
                shutil.copy(dep, dllfile)

        # The icons are installed next to the directory with the DLL files.
        iconsdir = os.path.join(os.path.dirname(args.dlldir), "share", "icons")

        makensis = [
            "makensis",
            "-V2",
            "-NOCD",
            "-DSRCDIR=" + args.srcdir,
            "-DBINDIR=" + destdir + prefix,
            "-DDLLDIR=" + dlldir,
            "-DICONSDIR=" + iconsdir,
            "-DOUTFILE=" + args.outfile,
        ]

        signcode_cmd = os.environ.get("SIGNCODE")
        if signcode_cmd:
            makensis += ["-DSIGNCODE=" + signcode_cmd]

        if args.cpu == "aarch64" or args.cpu == "x86_64":
            makensis += ["-DW64"]

        makensis += args.nsisargs
        subprocess.run(makensis, check=True)
    finally:
        print("Done.")


if __name__ == "__main__":
    main()
