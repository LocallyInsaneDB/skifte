# Third-party software in the Skifte download

Skifte itself is under the MIT license (`LICENSE.txt`). The download also contains these, unchanged:

| Software | License | Source |
|---|---|---|
| Qt 6 and PySide6 / shiboken6 | LGPL-3.0 (`LGPL-3.0.txt`, which builds on `GPL-3.0.txt`) | https://code.qt.io/cgit/pyside/pyside-setup.git/ and https://code.qt.io/cgit/qt/ |
| Python | PSF License (`Python.txt`) | https://github.com/python/cpython |
| OpenSSL (comes with Python and Qt) | Apache-2.0 (`Apache-2.0.txt`) | https://github.com/openssl/openssl |
| comtypes | MIT (`comtypes.txt`) | https://github.com/enthought/comtypes |
| pyvda | MIT (`pyvda.txt`) | https://github.com/mrob95/pyvda |
| PyInstaller bootloader | GPL-2.0 with an exception that allows bundling any program | https://github.com/pyinstaller/pyinstaller |

The exact versions are in `requirements.txt` in Skifte's repository, at the tag of the release.

Qt and PySide6 are separate DLLs in the `_internal` folder. You may replace them with your own compatible builds. Qt's
own third-party components are listed at https://doc.qt.io/qt-6/licenses-used-in-qt.html.
