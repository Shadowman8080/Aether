#!/usr/bin/env python3
"""Build open-vm-tools desktop userspace and its GTK C++ dependencies."""
from pathlib import Path
import runpy

build = runpy.run_path('/recipes/scripts/build-desktop-foundation.py')['build']

# glibc no longer ships Sun RPC/XDR; open-vm-tools needs libtirpc for its
# clipboard RPC headers and shared-folder helper.
build('libtirpc', 'autoconf', ['--disable-gssapi'])

# libtirpc 1.3.7 no longer ships rpcgen; open-vm-tools uses it to generate
# XDR/RPC stubs from its .x protocol files.
build('rpcsvc-proto', 'autoconf')

# open-vm-tools' dndcp plugin requires gtkmm-3.0, which needs this stack.
# The resolutionSet plugin itself only needs GTK3, which the image already has.
build('libsigc++', 'meson', ['-Dbuild-tests=false', '-Dbuild-examples=false',
                             '-Dbuild-documentation=false'])
build('cairomm', 'meson', ['-Dbuild-tests=false', '-Dbuild-examples=false',
                           '-Dbuild-documentation=false'])
build('glibmm', 'meson', ['-Dbuild-examples=false', '-Dbuild-documentation=false'])
build('atkmm', 'meson', ['-Dbuild-documentation=false'])
build('pangomm', 'meson', ['-Dbuild-documentation=false'])
build('gtkmm3', 'meson', ['-Dbuild-documentation=false', '-Dbuild-demos=false',
                          '-Dbuild-tests=false'])

# The X11 resolutionSet plugin needs Xinerama support enabled even for a
# single monitor: open-vm-tools only checks RandR >= 1.2 outputs there when
# NO_MULTIMON is not defined.
build('libXinerama', 'autoconf')

# open-vm-tools provides vmtoolsd, vmware-user-suid-wrapper, the X11 resolution
# plugin and the clipboard plugin. Kernel modules come from the Aether kernel.
build('open-vm-tools', 'autoconf', [
    '--with-gtk3', '--without-gtk4', '--without-icu', '--without-dnet',
    '--without-pam', '--without-ssl', '--without-xml2', '--without-xmlsec1',
    '--disable-vgauth', '--disable-containerinfo', '--disable-deploypkg',
    '--disable-resolutionkms', '--disable-vmwgfxctrl', '--enable-multimon',
    '--without-kernel-modules', '--disable-docs', '--disable-tests',
])

for name in ('/usr/bin/vmtoolsd', '/usr/bin/vmware-checkvm',
             '/usr/bin/vmware-user-suid-wrapper', '/usr/bin/vmware-vmblock-fuse',
             '/usr/bin/vmhgfs-fuse',
             '/usr/lib/open-vm-tools/plugins/vmusr/libdndcp.so',
             '/usr/lib/open-vm-tools/plugins/vmusr/libresolutionSet.so'):
    if not Path(name).is_file():
        raise SystemExit('open-vm-tools build did not produce ' + name)
print('VMware guest userspace installed.', flush=True)
