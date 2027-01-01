// SPDX-License-Identifier: GPL-2.0-or-later
#include <QAbstractItemView>
#include <QApplication>
#include <QButtonGroup>
#include <QCheckBox>
#include <QCloseEvent>
#include <QComboBox>
#include <QDialog>
#include <QDialogButtonBox>
#include <QFile>
#include <QFileDialog>
#include <QFileInfo>
#include <QFontMetrics>
#include <QFormLayout>
#include <QFrame>
#include <QHash>
#include <QHBoxLayout>
#include <QHeaderView>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QJsonValue>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QMessageBox>
#include <QMouseEvent>
#include <QPainter>
#include <QPainterPath>
#include <QProcess>
#include <QProgressBar>
#include <QPushButton>
#include <QRadioButton>
#include <QRegularExpression>
#include <QScreen>
#include <QScrollArea>
#include <QSet>
#include <QShowEvent>
#include <QSpinBox>
#include <QSslCertificate>
#include <QSvgRenderer>
#include <QTableWidget>
#include <QTextEdit>
#include <QTimer>
#include <QToolButton>
#include <QVBoxLayout>
#include <QWindow>
#include <QWizard>
#include <algorithm>
#include <cmath>

namespace {

constexpr double kPi = 3.14159265358979323846;

struct ZoneInfo {
    QString name;
    double latitude;
    double longitude;
};

QString heading(const QString &text) {
    return QStringLiteral("<span style=\"font-size:25px;font-weight:600;color:#151b2c;\">%1</span>")
        .arg(text.toHtmlEscaped());
}

QString muted(const QString &text) {
    return QStringLiteral("<span style=\"font-size:13px;color:#6b7385;\">%1</span>")
        .arg(text.toHtmlEscaped());
}

bool parseCoordinate(const QString &text, double &latitude, double &longitude) {
    const QString value = text.trimmed();
    int latitudeEnd = -1;
    for (int index = 1; index < value.size(); ++index) {
        if (value.at(index) == QLatin1Char('+') || value.at(index) == QLatin1Char('-')) {
            latitudeEnd = index;
            break;
        }
    }
    if (latitudeEnd > 0) {
        const QString latitudeText = value.mid(1, latitudeEnd - 1);
        const QString longitudeText = value.mid(latitudeEnd + 1);
        if ((latitudeText.size() == 4 || latitudeText.size() == 6) &&
            (longitudeText.size() == 5 || longitudeText.size() == 7)) {
            auto coordinate = [](const QString &digits, int degreeDigits) {
                double result = digits.left(degreeDigits).toDouble();
                result += digits.mid(degreeDigits, 2).toDouble() / 60.0;
                if (digits.size() > degreeDigits + 2) {
                    result += digits.mid(degreeDigits + 2, 2).toDouble() / 3600.0;
                }
                return result;
            };
            latitude = coordinate(latitudeText, 2);
            if (value.at(0) == QLatin1Char('-')) latitude = -latitude;
            longitude = coordinate(longitudeText, 3);
            if (value.at(latitudeEnd) == QLatin1Char('-')) longitude = -longitude;
            return true;
        }
    }
    static const QRegularExpression pattern(
        QStringLiteral("^([+-])(\\d{2})(\\d{2})([+-])(\\d{3})(\\d{2})$"));
    const QRegularExpressionMatch match = pattern.match(text.trimmed());
    if (!match.hasMatch()) return false;
    latitude = match.captured(2).toDouble() + match.captured(3).toDouble() / 60.0;
    if (match.captured(1) == QStringLiteral("-")) latitude = -latitude;
    longitude = match.captured(5).toDouble() + match.captured(6).toDouble() / 60.0;
    if (match.captured(4) == QStringLiteral("-")) longitude = -longitude;
    return true;
}

QVector<ZoneInfo> loadZones() {
    const QStringList tables{QStringLiteral("/usr/share/zoneinfo/zone1970.tab"),
                             QStringLiteral("/usr/share/zoneinfo/zone.tab")};
    QVector<ZoneInfo> zones;
    QSet<QString> seen;
    for (const QString &path : tables) {
        QFile file(path);
        if (!file.open(QIODevice::ReadOnly | QIODevice::Text)) continue;
        while (!file.atEnd()) {
            const QString line = QString::fromUtf8(file.readLine()).trimmed();
            if (line.isEmpty() || line.startsWith(QLatin1Char('#'))) continue;
            const QStringList fields = line.split(QLatin1Char('\t'));
            if (fields.size() < 3) continue;
            double latitude = 0.0, longitude = 0.0;
            if (!parseCoordinate(fields.at(1), latitude, longitude)) continue;
            const QString name = fields.at(2).trimmed();
            if (name.isEmpty() || seen.contains(name)) continue;
            seen.insert(name);
            zones.append(ZoneInfo{name, latitude, longitude});
        }
    }
    std::sort(zones.begin(), zones.end(), [](const ZoneInfo &a, const ZoneInfo &b) {
        return a.name < b.name;
    });
    return zones;
}

QString detectTimezone() {
    const QString link = QFileInfo(QStringLiteral("/etc/localtime")).symLinkTarget();
    const int marker = link.indexOf(QStringLiteral("/zoneinfo/"));
    if (marker >= 0) return link.mid(marker + 10);
    QProcess process;
    process.start(QStringLiteral("/usr/bin/timedatectl"),
                  {QStringLiteral("show"), QStringLiteral("-p"), QStringLiteral("Timezone"),
                   QStringLiteral("--value")});
    if (process.waitForFinished(2000) && process.exitCode() == 0) {
        const QString zone = QString::fromUtf8(process.readAllStandardOutput()).trimmed();
        if (!zone.isEmpty()) return zone;
    }
    QFile file(QStringLiteral("/etc/timezone"));
    if (file.open(QIODevice::ReadOnly | QIODevice::Text)) {
        const QString zone = QString::fromUtf8(file.readAll()).trimmed();
        if (!zone.isEmpty()) return zone;
    }
    return QStringLiteral("UTC");
}

QString detectKeyboard() {
    QString keymap;
    QFile file(QStringLiteral("/etc/vconsole.conf"));
    if (file.open(QIODevice::ReadOnly | QIODevice::Text)) {
        while (!file.atEnd()) {
            const QString line = QString::fromUtf8(file.readLine()).trimmed();
            if (line.startsWith(QStringLiteral("KEYMAP="))) {
                keymap = line.mid(7).trimmed();
            }
        }
    }
    static const QHash<QString, QString> layouts{
        {QStringLiteral("us"), QStringLiteral("us")},
        {QStringLiteral("uk"), QStringLiteral("gb")},
        {QStringLiteral("de"), QStringLiteral("de")},
        {QStringLiteral("de-latin1"), QStringLiteral("de")},
        {QStringLiteral("fr"), QStringLiteral("fr")},
        {QStringLiteral("es"), QStringLiteral("es")},
        {QStringLiteral("it"), QStringLiteral("it")},
        {QStringLiteral("pt-latin1"), QStringLiteral("pt")},
        {QStringLiteral("br-abnt2"), QStringLiteral("br")},
    };
    if (layouts.contains(keymap)) return layouts.value(keymap);
    QProcess localectl;
    localectl.start(QStringLiteral("/usr/bin/localectl"), {QStringLiteral("status")});
    if (localectl.waitForFinished(2000)) {
        const QString output = QString::fromUtf8(localectl.readAllStandardOutput());
        static const QRegularExpression pattern(QStringLiteral("X11 Layout:\\s*([a-zA-Z0-9,_-]+)"));
        const QRegularExpressionMatch match = pattern.match(output);
        if (match.hasMatch()) {
            const QString layout = match.captured(1).split(QLatin1Char(',')).first();
            if (layouts.contains(layout)) return layouts.value(layout);
            return layout;
        }
    }
    return QStringLiteral("us");
}

QStringList backupCandidates() {
    QStringList result;
    QFile file(QStringLiteral("/proc/mounts"));
    if (!file.open(QIODevice::ReadOnly | QIODevice::Text)) return result;
    while (!file.atEnd()) {
        const QString line = QString::fromUtf8(file.readLine()).trimmed();
        const QStringList fields = line.split(QLatin1Char(' '));
        if (fields.size() < 4) continue;
        QString path = fields.at(1);
        path.replace(QStringLiteral("\\040"), QStringLiteral(" "));
        path.replace(QStringLiteral("\\011"), QStringLiteral("\t"));
        path.replace(QStringLiteral("\\134"), QStringLiteral("\\"));
        if (!path.startsWith(QStringLiteral("/mnt/")) &&
            !path.startsWith(QStringLiteral("/media/")) &&
            !path.startsWith(QStringLiteral("/run/media/"))) {
            continue;
        }
        if (path.startsWith(QStringLiteral("/mnt/aether-install"))) continue;
        if (fields.at(3).split(QLatin1Char(',')).contains(QStringLiteral("ro"))) continue;
        if (!QFileInfo(path).isWritable()) continue;
        if (!result.contains(path)) result.append(path);
    }
    return result;
}

bool secureBootEnabled() {
    QFile file(QStringLiteral(
        "/sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c"));
    if (!file.open(QIODevice::ReadOnly)) return false;
    const QByteArray data = file.read(5);
    return data.size() == 5 && data.at(4) == 1;
}

bool secureBootSetupMode() {
    QFile file(QStringLiteral(
        "/sys/firmware/efi/efivars/SetupMode-8be4df61-93ca-11d2-aa0d-00e098032b8c"));
    if (!file.open(QIODevice::ReadOnly)) return false;
    const QByteArray data = file.read(5);
    return data.size() == 5 && data.at(4) == 1;
}

bool aetherKeyEnrolled() {
    QFile certificateFile(QStringLiteral("/usr/share/aether/secureboot/db.crt"));
    if (!certificateFile.open(QIODevice::ReadOnly)) return false;
    const QSslCertificate certificate(&certificateFile, QSsl::Pem);
    const QByteArray der = certificate.toDer();
    if (der.isEmpty()) return false;
    QFile dbFile(QStringLiteral(
        "/sys/firmware/efi/efivars/db-8be4df61-93ca-11d2-aa0d-00e098032b8c"));
    if (!dbFile.open(QIODevice::ReadOnly)) return false;
    return dbFile.readAll().contains(der);
}

QString secureBootSummary() {
    if (!QFileInfo::exists(QStringLiteral("/sys/firmware/efi/efivars"))) {
        return QStringLiteral("Not applicable (BIOS boot)");
    }
    if (secureBootEnabled()) {
        return aetherKeyEnrolled() ? QStringLiteral("Enabled (Aether signed chain)")
                                   : QStringLiteral("Enabled (Aether key not enrolled)");
    }
    if (secureBootSetupMode()) return QStringLiteral("Setup Mode (enrollment available)");
    return QStringLiteral("Disabled (signed chain installed)");
}

QPixmap renderLogo(int size) {
    QPixmap pixmap(size, size);
    pixmap.fill(Qt::transparent);
    QSvgRenderer renderer(QStringLiteral("/usr/share/icons/hicolor/scalable/apps/aether-logo.svg"));
    QPainter painter(&pixmap);
    if (renderer.isValid()) renderer.render(&painter, QRectF(0, 0, size, size));
    painter.end();
    return pixmap;
}

const QString kEfiTypeGuid = QStringLiteral("c12a7328-f81f-11d2-ba4b-00a0c93ec93b");
const QString kBiosBootTypeGuid = QStringLiteral("21686148-6449-6e6f-744e-656564454649");

QString formatSize(double bytes) {
    if (bytes >= 1024.0 * 1024.0 * 1024.0) {
        return QStringLiteral("%1 GiB").arg(bytes / (1024.0 * 1024.0 * 1024.0), 0, 'f', 1);
    }
    return QStringLiteral("%1 MiB").arg(qMax(1.0, bytes / (1024.0 * 1024.0)), 0, 'f', 0);
}

QString filesystemLabel(const QString &filesystem) {
    if (filesystem == QStringLiteral("ext4")) return QStringLiteral("Ext4");
    if (filesystem == QStringLiteral("ext3")) return QStringLiteral("Ext3");
    if (filesystem == QStringLiteral("ext2")) return QStringLiteral("Ext2");
    if (filesystem == QStringLiteral("fat32")) return QStringLiteral("FAT32");
    if (filesystem == QStringLiteral("swap")) return QStringLiteral("swap");
    return filesystem;
}

qint64 minimumPartitionMiB(const QString &role, const QString &filesystem,
                           const QString &mountPoint) {
    if (role == QStringLiteral("bios")) return 1;
    if (mountPoint == QStringLiteral("/")) return 12288;
    if (mountPoint == QStringLiteral("/boot")) return 256;
    if (role == QStringLiteral("efi") || mountPoint == QStringLiteral("/boot/efi")) return 64;
    if (filesystem == QStringLiteral("ext4") || filesystem == QStringLiteral("ext3") ||
        filesystem == QStringLiteral("ext2")) return 16;
    return 1;
}

QString minimumSizeMessage(const QString &role, const QString &filesystem,
                           const QString &mountPoint) {
    if (mountPoint == QStringLiteral("/"))
        return QStringLiteral("The root partition must be at least 12 GiB. Choose a larger partition or disk.");
    if (mountPoint == QStringLiteral("/boot"))
        return QStringLiteral("The /boot partition must be at least 256 MiB.");
    if (role == QStringLiteral("efi") || mountPoint == QStringLiteral("/boot/efi"))
        return QStringLiteral("The EFI system partition must be at least 64 MiB so FAT32 can be created.");
    if (filesystem == QStringLiteral("swap"))
        return QStringLiteral("A swap partition must be at least 1 MiB.");
    return QStringLiteral("A formatted %1 partition must be at least 16 MiB.").arg(filesystemLabel(filesystem));
}

QString roleDescription(const QString &role, const QString &filesystem) {
    if (role == QStringLiteral("efi")) return QStringLiteral("EFI System Partition");
    if (role == QStringLiteral("bios")) return QStringLiteral("BIOS boot partition");
    if (role == QStringLiteral("swap")) return QStringLiteral("Swap area");
    if (role == QStringLiteral("linux")) {
        return filesystemLabel(filesystem) + QStringLiteral(" journaling file system");
    }
    return QString();
}

struct ManualPartition {
    bool isNew = false;
    QString device;
    qint64 sizeBytes = 0;
    qint64 startSector = 0;
    QString originalFs;
    QString partType;
    bool efiType = false;
    QString role;         // "", "efi", "bios", "linux", "swap"
    QString filesystem;   // "", "ext4", "ext3", "ext2", "fat32", "swap"
    QString mountPoint;   // "", "/", "/boot", "/boot/efi"
    bool format = false;
    bool deleted = false;
    qint64 newSizeMib = -1;  // -1 means all remaining free space
};

} // namespace

class PartitionDialog final : public QDialog {
public:
    PartitionDialog(const ManualPartition &initial, bool uefi, bool gptTable,
                    qint64 freeMiB, const QStringList &usedMounts, QWidget *parent = nullptr)
        : QDialog(parent), m_initial(initial), m_uefi(uefi), m_gpt(gptTable),
          m_freeMiB(qMax<qint64>(0, freeMiB)), m_usedMounts(usedMounts) {
        setWindowTitle(initial.isNew ? tr("Add partition") : tr("Edit partition"));
        setModal(true);
        setMinimumWidth(480);
        auto *layout = new QVBoxLayout(this);
        layout->setContentsMargins(22, 20, 22, 18);
        layout->setSpacing(12);
        auto *title = new QLabel;
        title->setTextFormat(Qt::RichText);
        if (initial.isNew) {
            title->setText(tr("<b>New partition</b><br><span style=\"color:#6b7385;font-size:12px\">"
                              "%1 of unallocated space is available on this disk.</span>")
                               .arg(formatSize(m_freeMiB * 1024.0 * 1024.0)));
        } else {
            const QString current = initial.originalFs.isEmpty()
                ? tr("no filesystem detected") : initial.originalFs;
            title->setText(tr("<b>%1</b><br><span style=\"color:#6b7385;font-size:12px\">%2 · %3</span>")
                               .arg(initial.device.toHtmlEscaped(), formatSize(initial.sizeBytes),
                                    current));
        }
        layout->addWidget(title);
        auto *form = new QFormLayout;
        form->setHorizontalSpacing(14);
        form->setVerticalSpacing(10);
        if (initial.isNew) {
            m_remaining = new QCheckBox(tr("Use all remaining free space"));
            m_remaining->setChecked(initial.newSizeMib <= 0);
            form->addRow(QString(), m_remaining);
            m_size = new QSpinBox;
            m_size->setRange(1, static_cast<int>(qMax<qint64>(1, m_freeMiB)));
            m_size->setSuffix(tr(" MiB"));
            const qint64 shown = initial.newSizeMib > 0
                ? qMin<qint64>(initial.newSizeMib, qMax<qint64>(1, m_freeMiB))
                : qMin<qint64>(qMax<qint64>(1, m_freeMiB), 4096);
            m_size->setValue(static_cast<int>(qMax<qint64>(1, shown)));
            form->addRow(tr("Size"), m_size);
        }
        m_useAs = new QComboBox;
        m_mount = new QComboBox;
        form->addRow(tr("Use as"), m_useAs);
        form->addRow(tr("Mount point"), m_mount);
        if (!initial.isNew) {
            m_format = new QCheckBox(tr("Format this partition (erases all data on it)"));
            form->addRow(QString(), m_format);
        }
        layout->addLayout(form);
        m_warning = new QLabel;
        m_warning->setWordWrap(true);
        m_warning->setStyleSheet(QStringLiteral(
            "color:#8a3b12;background:#fff1e6;border:1px solid #f2c9a8;border-radius:8px;"
            "padding:10px;font-size:12px;"));
        layout->addWidget(m_warning);
        auto *buttons = new QDialogButtonBox(QDialogButtonBox::Cancel);
        m_accept = buttons->addButton(initial.isNew ? tr("Add") : tr("Save"),
                                      QDialogButtonBox::AcceptRole);
        layout->addWidget(buttons);

        auto addChoice = [this](const QString &key, const QString &label) {
            m_useAs->addItem(label, key);
        };
        if (!initial.isNew) {
            addChoice(QStringLiteral("none"), tr("Do not use this partition (leave unchanged)"));
        }
        if (uefi && gptTable && canUseMount(QStringLiteral("/boot/efi")) &&
            (initial.isNew || initial.efiType || initial.originalFs == QStringLiteral("vfat") ||
             initial.role == QStringLiteral("efi"))) {
            addChoice(QStringLiteral("efi"), tr("EFI system partition (FAT32)"));
        }
        if (gptTable && !uefi &&
            (initial.isNew || initial.role == QStringLiteral("bios") ||
             initial.partType.compare(kBiosBootTypeGuid, Qt::CaseInsensitive) == 0)) {
            addChoice(QStringLiteral("bios"), tr("BIOS boot partition (1 MiB)"));
        }
        addChoice(QStringLiteral("ext4"), tr("Ext4 journaling file system"));
        addChoice(QStringLiteral("ext3"), tr("Ext3 journaling file system"));
        addChoice(QStringLiteral("ext2"), tr("Ext2 journaling file system"));
        addChoice(QStringLiteral("swap"), tr("Swap area"));

        QString initialKey;
        if (initial.role == QStringLiteral("efi")) initialKey = QStringLiteral("efi");
        else if (initial.role == QStringLiteral("bios")) initialKey = QStringLiteral("bios");
        else if (initial.role == QStringLiteral("swap")) initialKey = QStringLiteral("swap");
        else if (initial.role == QStringLiteral("linux")) initialKey = initial.filesystem;
        else if (!initial.isNew) initialKey = QStringLiteral("none");
        if (initialKey.isEmpty() || m_useAs->findData(initialKey) < 0) {
            if (uefi && gptTable && canUseMount(QStringLiteral("/boot/efi"))) {
                initialKey = QStringLiteral("efi");
            } else {
                initialKey = QStringLiteral("ext4");
            }
            if (m_useAs->findData(initialKey) < 0) initialKey = m_useAs->itemData(0).toString();
        }
        m_useAs->setCurrentIndex(qMax(0, m_useAs->findData(initialKey)));

        if (m_remaining) {
            connect(m_remaining, &QCheckBox::toggled, this, [this](bool on) {
                if (m_size) {
                    m_size->setEnabled(!on && m_useAs->currentData().toString() != QStringLiteral("bios"));
                }
            });
        }
        connect(m_useAs, qOverload<int>(&QComboBox::currentIndexChanged), this, [this](int) {
            onUseAsChanged();
        });
        if (m_format) {
            connect(m_format, &QCheckBox::toggled, this, [this](bool) { updateWarning(); });
        }
        connect(buttons, &QDialogButtonBox::rejected, this, &QDialog::reject);
        connect(m_accept, &QPushButton::clicked, this, [this] {
            if (m_initial.isNew && m_useAs->currentData().toString() != QStringLiteral("bios") &&
                !m_remaining->isChecked() && m_size->value() > m_freeMiB) {
                QMessageBox::warning(this, tr("Not enough free space"),
                                     tr("The partition is larger than the unallocated space on this disk."));
                return;
            }
            accept();
        });
        onUseAsChanged();
    }

    ManualPartition result() const {
        ManualPartition value = m_initial;
        const QString key = m_useAs->currentData().toString();
        if (key.isEmpty() || key == QStringLiteral("none")) {
            value.role.clear();
            value.filesystem.clear();
            value.mountPoint.clear();
            value.format = false;
            if (!value.isNew) {
                value.deleted = false;
                return value;
            }
        }
        if (key == QStringLiteral("efi")) {
            value.role = QStringLiteral("efi");
            value.filesystem = QStringLiteral("fat32");
            value.mountPoint = QStringLiteral("/boot/efi");
        } else if (key == QStringLiteral("bios")) {
            value.role = QStringLiteral("bios");
            value.filesystem.clear();
            value.mountPoint.clear();
        } else if (key == QStringLiteral("swap")) {
            value.role = QStringLiteral("swap");
            value.filesystem = QStringLiteral("swap");
            value.mountPoint.clear();
        } else {
            value.role = QStringLiteral("linux");
            value.filesystem = key;
            value.mountPoint = m_mount->currentData().toString();
        }
        if (value.isNew) {
            value.format = true;
            value.deleted = false;
            if (key == QStringLiteral("bios")) value.newSizeMib = 1;
            else if (m_remaining->isChecked()) value.newSizeMib = -1;
            else value.newSizeMib = m_size->value();
        } else {
            value.format = key == QStringLiteral("efi") ? m_format->isChecked()
                                                        : key != QStringLiteral("bios");
            value.deleted = false;
        }
        return value;
    }

private:
    bool canUseMount(const QString &mount) const {
        return !m_usedMounts.contains(mount);
    }

    void onUseAsChanged() {
        const QString key = m_useAs->currentData().toString();
        if (m_remaining && m_size) {
            const bool bios = key == QStringLiteral("bios");
            if (bios) {
                m_remaining->setChecked(false);
                m_remaining->setEnabled(false);
                m_size->setValue(1);
                m_size->setEnabled(false);
            } else {
                m_remaining->setEnabled(true);
                m_size->setEnabled(!m_remaining->isChecked());
            }
        }
        const QString keep = m_mount->currentData().toString();
        m_mount->clear();
        if (key == QStringLiteral("efi")) {
            m_mount->addItem(QStringLiteral("/boot/efi"), QStringLiteral("/boot/efi"));
            m_mount->setEnabled(true);
        } else if (key == QStringLiteral("ext4") || key == QStringLiteral("ext3") ||
                   key == QStringLiteral("ext2")) {
            m_mount->addItem(tr("None"), QString());
            if (canUseMount(QStringLiteral("/"))) {
                m_mount->addItem(QStringLiteral("/"), QStringLiteral("/"));
            }
            if (canUseMount(QStringLiteral("/boot"))) {
                m_mount->addItem(QStringLiteral("/boot"), QStringLiteral("/boot"));
            }
            QString wanted = m_mountInitialized ? keep : m_initial.mountPoint;
            if (wanted.isEmpty() && m_initial.isNew) {
                if (m_mount->findData(QStringLiteral("/")) >= 0) wanted = QStringLiteral("/");
                else if (m_mount->findData(QStringLiteral("/boot")) >= 0) wanted = QStringLiteral("/boot");
            }
            int index = m_mount->findData(wanted);
            if (index < 0) index = m_mount->findData(QString());
            if (index >= 0) m_mount->setCurrentIndex(index);
            m_mount->setEnabled(true);
        } else {
            m_mount->addItem(tr("None"), QString());
            m_mount->setEnabled(false);
        }
        m_mountInitialized = true;
        if (m_format && !m_initial.isNew) {
            if (key == QStringLiteral("none") || key.isEmpty() || key == QStringLiteral("bios")) {
                m_format->setChecked(false);
                m_format->setEnabled(false);
            } else if (key == QStringLiteral("efi")) {
                const bool mustFormat = m_initial.originalFs != QStringLiteral("vfat") || !m_initial.efiType;
                m_format->setChecked(mustFormat ? true
                    : (m_initial.role == QStringLiteral("efi") ? m_initial.format : false));
                m_format->setEnabled(!mustFormat);
                m_format->setText(tr("Format this partition as FAT32 (erases all data on it)"));
            } else {
                m_format->setChecked(true);
                m_format->setEnabled(false);
                m_format->setText(tr("Format this partition (erases all data on it)"));
            }
        }
        updateWarning();
    }

    void updateWarning() {
        if (!m_warning) return;
        const QString key = m_useAs->currentData().toString();
        if (m_initial.isNew) {
            if (key == QStringLiteral("bios")) {
                m_warning->setText(tr("A BIOS boot partition is 1 MiB and holds no filesystem or data. "
                                      "Legacy BIOS firmware on GPT disks uses it to start GRUB."));
            } else {
                m_warning->setText(tr("Warning: the new partition will be formatted when installation starts."));
            }
        } else if (key == QStringLiteral("none") || key.isEmpty()) {
            m_warning->setText(tr("This partition will not be changed."));
        } else if (m_format && m_format->isChecked()) {
            m_warning->setText(tr("Warning: all data on %1 will be permanently erased when installation starts. "
                                  "This cannot be undone.").arg(m_initial.device));
        } else {
            m_warning->setText(tr("This partition is kept and used without formatting."));
        }
    }

    ManualPartition m_initial;
    bool m_uefi = false;
    bool m_gpt = false;
    qint64 m_freeMiB = 0;
    QStringList m_usedMounts;
    QCheckBox *m_remaining = nullptr;
    QSpinBox *m_size = nullptr;
    QComboBox *m_useAs = nullptr;
    QComboBox *m_mount = nullptr;
    QCheckBox *m_format = nullptr;
    QLabel *m_warning = nullptr;
    QPushButton *m_accept = nullptr;
    bool m_mountInitialized = false;
};

class TimezoneMap final : public QWidget {
    Q_OBJECT
public:
    explicit TimezoneMap(const QVector<ZoneInfo> &zones, QWidget *parent = nullptr)
        : QWidget(parent), m_zones(zones) {
        setMinimumSize(240, 140);
        setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Preferred);
        setMouseTracking(true);
        setCursor(Qt::PointingHandCursor);
        m_renderer.load(QStringLiteral(":/aether/world.svg"));
    }

    void setZone(const QString &zone) {
        if (m_zone == zone) return;
        m_zone = zone;
        update();
    }

    QString zone() const { return m_zone; }

    QSize sizeHint() const override { return QSize(520, 280); }

signals:
    void zonePicked(const QString &zone);

protected:
    void paintEvent(QPaintEvent *) override {
        QPainter painter(this);
        painter.setRenderHint(QPainter::Antialiasing);
        const QRectF area = mapArea();
        QPainterPath clip;
        clip.addRoundedRect(area, 16, 16);
        painter.save();
        painter.setClipPath(clip);
        painter.fillRect(area, QColor(QStringLiteral("#eef4fc")));
        if (m_renderer.isValid()) m_renderer.render(&painter, area);
        for (const ZoneInfo &zone : m_zones) {
            const QPointF point = project(zone.latitude, zone.longitude, area);
            const bool selected = zone.name == m_zone;
            painter.setPen(Qt::NoPen);
            painter.setBrush(selected ? QColor(QStringLiteral("#5b6cf9"))
                                      : QColor(61, 84, 137, 110));
            const double radius = selected ? 5.0 : 2.1;
            painter.drawEllipse(point, radius, radius);
            if (selected) {
                painter.setBrush(Qt::NoBrush);
                painter.setPen(QPen(Qt::white, 2));
                painter.drawEllipse(point, 8, 8);
            }
        }
        if (!m_zone.isEmpty()) {
            for (const ZoneInfo &zone : m_zones) {
                if (zone.name != m_zone) continue;
                const QPointF point = project(zone.latitude, zone.longitude, area);
                QFont labelFont = font();
                labelFont.setPointSize(9);
                const QFontMetrics metrics(labelFont);
                const int width = metrics.horizontalAdvance(zone.name) + 18;
                QRectF label(point.x() + 12, point.y() - 13, width, 26);
                if (label.right() > area.right()) label.moveLeft(point.x() - width - 12);
                if (label.top() < area.top()) label.moveTop(point.y() + 12);
                painter.setPen(Qt::NoPen);
                painter.setBrush(QColor(QStringLiteral("#5b6cf9")));
                painter.drawRoundedRect(label, 7, 7);
                painter.setFont(labelFont);
                painter.setPen(Qt::white);
                painter.drawText(label, Qt::AlignCenter, zone.name);
                break;
            }
        }
        if (m_hovered >= 0 && m_zones.at(m_hovered).name != m_zone) {
            const ZoneInfo &zone = m_zones.at(m_hovered);
            const QPointF point = project(zone.latitude, zone.longitude, area);
            QFont labelFont = font();
            labelFont.setPointSize(9);
            const QFontMetrics metrics(labelFont);
            const int width = metrics.horizontalAdvance(zone.name) + 18;
            QRectF label(point.x() + 12, point.y() - 13, width, 26);
            if (label.right() > area.right()) label.moveLeft(point.x() - width - 12);
            if (label.top() < area.top()) label.moveTop(point.y() + 12);
            painter.setPen(Qt::NoPen);
            painter.setBrush(QColor(23, 33, 61, 235));
            painter.drawRoundedRect(label, 7, 7);
            painter.setFont(labelFont);
            painter.setPen(Qt::white);
            painter.drawText(label, Qt::AlignCenter, zone.name);
        }
        painter.restore();
        painter.setPen(QPen(QColor(179, 196, 227), 1));
        painter.setBrush(Qt::NoBrush);
        painter.drawRoundedRect(area.adjusted(0.5, 0.5, -0.5, -0.5), 16, 16);
    }

    void mousePressEvent(QMouseEvent *event) override {
        if (event->button() != Qt::LeftButton) return;
        const int index = nearest(event->position());
        if (index < 0) return;
        m_zone = m_zones.at(index).name;
        emit zonePicked(m_zone);
        update();
    }

    void mouseMoveEvent(QMouseEvent *event) override {
        const int index = nearest(event->position());
        if (index == m_hovered) return;
        m_hovered = index;
        setToolTip(index >= 0 ? m_zones.at(index).name : QString());
        update();
    }

    void leaveEvent(QEvent *) override {
        m_hovered = -1;
        update();
    }

private:
    QRectF mapArea() const { return QRectF(rect()).adjusted(8, 8, -8, -8); }

    QPointF project(double latitude, double longitude, const QRectF &area) const {
        return QPointF(area.left() + (longitude + 180.0) / 360.0 * area.width(),
                       area.top() + (90.0 - latitude) / 180.0 * area.height());
    }

    int nearest(const QPointF &position) const {
        const QRectF area = mapArea();
        if (!area.contains(position)) return -1;
        const double longitude = (position.x() - area.left()) / area.width() * 360.0 - 180.0;
        const double latitude = 90.0 - (position.y() - area.top()) / area.height() * 180.0;
        const double cosine = std::cos(latitude * kPi / 180.0);
        int best = -1;
        double bestDistance = 1e9;
        for (int index = 0; index < m_zones.size(); ++index) {
            const ZoneInfo &zone = m_zones.at(index);
            const double latitudeDelta = zone.latitude - latitude;
            double longitudeDelta = std::fmod(std::abs(zone.longitude - longitude), 360.0);
            if (longitudeDelta > 180.0) longitudeDelta = 360.0 - longitudeDelta;
            const double distance = latitudeDelta * latitudeDelta +
                                    longitudeDelta * longitudeDelta * cosine * cosine;
            if (distance < bestDistance) {
                bestDistance = distance;
                best = index;
            }
        }
        return best;
    }

    QSvgRenderer m_renderer;
    QVector<ZoneInfo> m_zones;
    QString m_zone;
    int m_hovered = -1;
};

class Installer final : public QWizard {
    Q_OBJECT
public:
    Installer() {
        setWindowTitle(tr("Install Aether Linux"));
        // 1080x700 is the design size. fitToScreen() shrinks it to fit small screens.
        resize(1080, 700);
        setMinimumSize(480, 360);
        setWizardStyle(QWizard::ModernStyle);
        setOption(QWizard::NoBackButtonOnStartPage);
        setOption(QWizard::NoBackButtonOnLastPage);
        setOption(QWizard::NoCancelButtonOnLastPage);
        setButtonText(QWizard::FinishButton, tr("Close"));
        setTitleFormat(Qt::RichText);
        setSubTitleFormat(Qt::RichText);
        setStyleSheet(QStringLiteral(R"(
            QWizard { background: #f5f7fc; }
            QWizardPage { background: transparent; }
            QWizard QLabel { color: #1a2133; font-size: 13px; }
            QLabel#hint { color: #737c91; font-size: 12px; }
            QLabel#tagline { color: #5b6478; font-size: 15px; }
            QLabel#cardTitle { font-size: 14px; font-weight: 600; color: #1a2133; }
            QLabel#summary { font-size: 13px; }
            QLabel#warning { color: #8a3b12; background: #fff1e6; border: 1px solid #f2c9a8;
                             border-radius: 8px; padding: 10px; font-size: 12px; }
            QLabel#zoneLabel { color: #4b566f; font-size: 13px; font-weight: 500; }
            QFrame#card { background: #ffffff; border: 1px solid #e0e5f0; border-radius: 12px; }
            QLineEdit, QComboBox {
                background: #ffffff; color: #1a2133; padding: 8px 10px;
                border: 1px solid #d5dbe9; border-radius: 8px; min-height: 20px;
            }
            QLineEdit:focus, QComboBox:focus { border: 2px solid #5b6cf9; padding: 7px 9px; }
            QLineEdit:disabled, QComboBox:disabled { background: #f3f4f8; color: #9aa1b5;
                                                      border-color: #e3e6ef; }
            QComboBox::drop-down { border: none; width: 24px; }
            QToolButton#reveal:disabled { color: #b9bfd1; }
            QCheckBox:disabled { color: #9aa1b5; }
            QListWidget { background: #ffffff; border: 1px solid #d5dbe9; border-radius: 10px;
                          padding: 4px; }
            QListWidget::item { padding: 5px 6px; border-radius: 6px; }
            QListWidget::item:selected { background: #e7eaff; color: #1a2133; }
            QTableWidget { background: #ffffff; border: 1px solid #d5dbe9; border-radius: 10px;
                           gridline-color: #edf0f7; }
            QTableWidget::item { padding: 4px 6px; }
            QTableWidget::item:selected { background: #e7eaff; color: #1a2133; }
            QHeaderView::section { background: #f4f6fb; color: #5b6478; border: none;
                                   border-bottom: 1px solid #e0e5f0; padding: 6px; font-weight: 600; }
            QPushButton {
                background: #edf0f8; border: 1px solid #d8ddec; border-radius: 9px;
                padding: 9px 20px; color: #232b3f; font-weight: 500;
            }
            QPushButton:hover { background: #e3e8f5; }
            QPushButton:default { background: #5b6cf9; border-color: #5b6cf9; color: #ffffff; }
            QPushButton:default:hover { background: #4c5de8; }
            QPushButton:disabled { color: #9aa1b5; background: #f0f2f7; border-color: #e3e6ef; }
            QToolButton#reveal { border: none; color: #5b6cf9; font-weight: 600; padding: 0 6px; }
            QToolButton#reveal:hover { color: #3f51d6; }
            QCheckBox { spacing: 8px; }
            QProgressBar { border: 1px solid #d5dbe9; border-radius: 7px; background: #ffffff;
                           min-height: 14px; text-align: center; }
            QProgressBar::chunk { background: #5b6cf9; border-radius: 6px; }
            QTextEdit { background: #ffffff; border: 1px solid #d5dbe9; border-radius: 10px;
                        color: #4a5368; font-family: "DejaVu Sans Mono", monospace; font-size: 11px; }
        )"));

        zones = loadZones();

        const QString detectedZone = detectTimezone();
        bool zonePresent = false;
        for (const ZoneInfo &zone : zones) {
            if (zone.name == detectedZone) {
                zonePresent = true;
                break;
            }
        }
        if (!zonePresent && !detectedZone.isEmpty()) {
            zones.append(ZoneInfo{detectedZone, 0.0, 0.0});
            std::sort(zones.begin(), zones.end(), [](const ZoneInfo &a, const ZoneInfo &b) {
                return a.name < b.name;
            });
        }

        auto *welcomePage = makePage(welcomeId, tr("Welcome"), tr("Install Aether on this computer."));
        auto *welcomeLayout = new QVBoxLayout(welcomePage);
        welcomeLayout->setContentsMargins(12, 8, 12, 8);
        welcomeLayout->setSpacing(16);
        auto *hero = new QHBoxLayout;
        hero->setSpacing(22);
        auto *logo = new QLabel;
        logo->setPixmap(renderLogo(104));
        logo->setFixedSize(104, 104);
        hero->addWidget(logo, 0, Qt::AlignTop);
        auto *intro = new QVBoxLayout;
        intro->setSpacing(6);
        auto *name = new QLabel(QStringLiteral(
            "<span style=\"font-size:28px;font-weight:600;color:#151b2c\">Aether Linux 0.3</span>"));
        auto *tagline = new QLabel(tr("A calm, modern desktop that stays out of your way."));
        tagline->setObjectName(QStringLiteral("tagline"));
        auto *body = new QLabel(tr(
            "We will set up your region, choose a disk, and create your account.\n\n"
            "Only the disk you select is erased. Nothing changes until you confirm at the end."));
        body->setWordWrap(true);
        intro->addWidget(name);
        intro->addWidget(tagline);
        intro->addSpacing(10);
        intro->addWidget(body);
        intro->addStretch();
        hero->addLayout(intro, 1);
        welcomeLayout->addLayout(hero);
        auto *liveNote = new QLabel(tr("This live session keeps no changes after shutdown."));
        liveNote->setObjectName(QStringLiteral("hint"));
        welcomeLayout->addWidget(liveNote);
        welcomeLayout->addStretch();

        auto *regionPage = makePage(regionId, tr("Where are you?"),
                                    tr("Aether detected your time zone and keyboard. Adjust them if needed."));
        auto *regionLayout = new QHBoxLayout(regionPage);
        regionLayout->setContentsMargins(10, 6, 10, 6);
        regionLayout->setSpacing(24);
        auto *mapColumn = new QVBoxLayout;
        mapColumn->setSpacing(10);
        zoneMap = new TimezoneMap(zones);
        mapColumn->addWidget(zoneMap, 0);
        zoneLabel = new QLabel;
        zoneLabel->setObjectName(QStringLiteral("zoneLabel"));
        zoneLabel->setMinimumHeight(22);
        mapColumn->addWidget(zoneLabel);
        mapColumn->addStretch();
        regionLayout->addLayout(mapColumn, 3);
        auto *sideColumn = new QVBoxLayout;
        sideColumn->setSpacing(10);
        zoneSearch = new QLineEdit;
        zoneSearch->setPlaceholderText(tr("Search time zones"));
        zoneSearch->setClearButtonEnabled(true);
        sideColumn->addWidget(zoneSearch);
        zoneList = new QListWidget;
        zoneList->setAlternatingRowColors(false);
        zoneList->setUniformItemSizes(true);
        for (const ZoneInfo &zone : zones) {
            auto *item = new QListWidgetItem(zone.name);
            item->setData(Qt::UserRole, zone.name);
            zoneList->addItem(item);
        }
        sideColumn->addWidget(zoneList, 1);
        auto *keyboardForm = new QFormLayout;
        keyboardForm->setContentsMargins(0, 4, 0, 0);
        keyboard = new QComboBox;
        keyboard->addItem(tr("English (US)"), QStringLiteral("us"));
        keyboard->addItem(tr("English (UK)"), QStringLiteral("gb"));
        keyboard->addItem(tr("German"), QStringLiteral("de"));
        keyboard->addItem(tr("French"), QStringLiteral("fr"));
        keyboard->addItem(tr("Spanish"), QStringLiteral("es"));
        keyboard->addItem(tr("Italian"), QStringLiteral("it"));
        keyboard->addItem(tr("Portuguese"), QStringLiteral("pt"));
        keyboard->addItem(tr("Portuguese (Brazil)"), QStringLiteral("br"));
        keyboardForm->addRow(tr("Keyboard layout"), keyboard);
        sideColumn->addLayout(keyboardForm);
        regionLayout->addLayout(sideColumn, 2);

        connect(zoneSearch, &QLineEdit::textChanged, this, [this](const QString &text) {
            for (int index = 0; index < zoneList->count(); ++index) {
                QListWidgetItem *item = zoneList->item(index);
                item->setHidden(!item->text().contains(text, Qt::CaseInsensitive));
            }
        });
        connect(zoneList, &QListWidget::currentItemChanged, this,
                [this](QListWidgetItem *current, QListWidgetItem *) {
                    if (!current || syncingZone) return;
                    selectZone(current->data(Qt::UserRole).toString(), true);
                });
        connect(zoneMap, &TimezoneMap::zonePicked, this, [this](const QString &zone) {
            selectZone(zone, true);
        });

        selectZone(detectedZone);

        const QString detectedKeyboard = detectKeyboard();
        const int keyboardIndex = keyboard->findData(detectedKeyboard);
        if (keyboardIndex >= 0) keyboard->setCurrentIndex(keyboardIndex);

        auto *diskPage = makePage(diskId, tr("Disk setup"),
                                  tr("Select an unmounted disk of at least 16 GiB, then erase it or set up partitions manually."));
        auto *diskLayout = new QVBoxLayout(diskPage);
        diskLayout->setContentsMargins(10, 4, 10, 4);
        diskLayout->setSpacing(10);
        disks = new QComboBox;
        disks->setAccessibleName(tr("Installation disk"));
        auto *diskRow = new QHBoxLayout();
        diskRow->setSpacing(8);
        diskRow->addWidget(disks, 1);
        auto *refresh = new QPushButton(tr("Refresh"));
        diskRow->addWidget(refresh);
        diskLayout->addLayout(diskRow);
        connect(refresh, &QPushButton::clicked, this, [this] { refreshDisks(); });
        auto *typeCard = new QFrame;
        typeCard->setObjectName(QStringLiteral("card"));
        auto *typeLayout = new QVBoxLayout(typeCard);
        typeLayout->setContentsMargins(14, 10, 14, 10);
        typeLayout->setSpacing(4);
        auto *typeTitle = new QLabel(tr("Installation type"));
        typeTitle->setObjectName(QStringLiteral("cardTitle"));
        typeLayout->addWidget(typeTitle);
        auto *modeGroup = new QButtonGroup(this);
        autoRadio = new QRadioButton(tr("Erase disk and install Aether"));
        autoRadio->setChecked(true);
        autoRadio->setAccessibleName(tr("Erase disk and install Aether"));
        manualRadio = new QRadioButton(tr("Manual partitioning"));
        manualRadio->setAccessibleName(tr("Manual partitioning"));
        modeGroup->addButton(autoRadio);
        modeGroup->addButton(manualRadio);
        typeLayout->addWidget(autoRadio);
        auto *autoHint = new QLabel(tr(
            "Warning: the entire selected disk is erased. Aether creates a 512 MiB EFI system partition, "
            "a 1 GiB /boot partition and an ext4 root partition that fills the rest of the disk."));
        autoHint->setObjectName(QStringLiteral("hint"));
        autoHint->setWordWrap(true);
        autoHint->setContentsMargins(24, 0, 0, 6);
        typeLayout->addWidget(autoHint);
        typeLayout->addWidget(manualRadio);
        auto *manualHint = new QLabel(tr(
            "Create, edit or delete partitions and choose the filesystem and mount point for each one. "
            "Partitions marked for formatting are erased when installation starts."));
        manualHint->setObjectName(QStringLiteral("hint"));
        manualHint->setWordWrap(true);
        manualHint->setContentsMargins(24, 0, 0, 4);
        typeLayout->addWidget(manualHint);
        diskLayout->addWidget(typeCard);

        manualPanel = new QWidget;
        auto *manualLayout = new QVBoxLayout(manualPanel);
        manualLayout->setContentsMargins(0, 0, 0, 0);
        manualLayout->setSpacing(6);
        manualDiskInfo = new QLabel;
        manualDiskInfo->setTextFormat(Qt::RichText);
        manualDiskInfo->setWordWrap(true);
        manualLayout->addWidget(manualDiskInfo);
        manualTable = new QTableWidget(0, 5);
        manualTable->setHorizontalHeaderLabels({tr("Device"), tr("Size"), tr("Type"),
                                               tr("Mount point"), tr("Format")});
        manualTable->verticalHeader()->setVisible(false);
        manualTable->horizontalHeader()->setSectionResizeMode(0, QHeaderView::ResizeToContents);
        manualTable->horizontalHeader()->setSectionResizeMode(1, QHeaderView::ResizeToContents);
        manualTable->horizontalHeader()->setSectionResizeMode(2, QHeaderView::Stretch);
        manualTable->horizontalHeader()->setSectionResizeMode(3, QHeaderView::ResizeToContents);
        manualTable->horizontalHeader()->setSectionResizeMode(4, QHeaderView::ResizeToContents);
        manualTable->setSelectionBehavior(QAbstractItemView::SelectRows);
        manualTable->setSelectionMode(QAbstractItemView::SingleSelection);
        manualTable->setEditTriggers(QAbstractItemView::NoEditTriggers);
        manualTable->setMinimumHeight(135);
        manualTable->setAccessibleName(tr("Partitions on the selected disk"));
        manualLayout->addWidget(manualTable);
        manualFreeLabel = new QLabel;
        manualFreeLabel->setObjectName(QStringLiteral("hint"));
        manualFreeLabel->setWordWrap(true);
        manualLayout->addWidget(manualFreeLabel);
        auto *manualButtons = new QHBoxLayout;
        manualButtons->setSpacing(8);
        manualNewTableButton = new QPushButton(tr("New partition table…"));
        manualAdd = new QPushButton(tr("Add partition…"));
        manualEdit = new QPushButton(tr("Edit…"));
        manualDelete = new QPushButton(tr("Delete"));
        manualReset = new QPushButton(tr("Reset"));
        manualButtons->addWidget(manualNewTableButton);
        manualButtons->addWidget(manualAdd);
        manualButtons->addWidget(manualEdit);
        manualButtons->addWidget(manualDelete);
        manualButtons->addStretch();
        manualButtons->addWidget(manualReset);
        manualLayout->addLayout(manualButtons);
        manualPanel->setVisible(false);
        diskLayout->addWidget(manualPanel);
        connect(autoRadio, &QRadioButton::toggled, this, [this](bool checked) {
            if (manualPanel) manualPanel->setVisible(!checked);
            updateManualButtons();
            updateManualFreeLabel();
        });
        connect(disks, qOverload<int>(&QComboBox::currentIndexChanged), this, [this](int) {
            if (!populatingDisks) reloadManualFromDisk();
        });
        connect(manualNewTableButton, &QPushButton::clicked, this, [this] { newPartitionTableDialog(); });
        connect(manualAdd, &QPushButton::clicked, this, [this] { addManualPartition(); });
        connect(manualEdit, &QPushButton::clicked, this, [this] { editManualPartition(); });
        connect(manualDelete, &QPushButton::clicked, this, [this] { deleteManualPartition(); });
        connect(manualReset, &QPushButton::clicked, this, [this] { reloadManualFromDisk(); });
        connect(manualTable, &QTableWidget::itemSelectionChanged, this, [this] { updateManualButtons(); });
        connect(manualTable, &QTableWidget::cellDoubleClicked, this, [this](int, int) {
            editManualPartition();
        });
        if (secureBootSetupMode()) {
            auto *enrollCard = new QFrame;
            enrollCard->setObjectName(QStringLiteral("card"));
            auto *enrollLayout = new QVBoxLayout(enrollCard);
            enrollLayout->setContentsMargins(16, 14, 16, 14);
            enrollLayout->setSpacing(8);
            auto *enrollTitle = new QLabel(tr("Secure Boot key enrollment"));
            enrollTitle->setObjectName(QStringLiteral("cardTitle"));
            auto *enrollText = new QLabel(tr(
                "Firmware is in Setup Mode. Enroll Aether's public Secure Boot key now, then reboot "
                "before installing. Aether will install a signed shim, GRUB and kernel."));
            enrollText->setWordWrap(true);
            auto *enroll = new QPushButton(tr("Enroll Aether Secure Boot key"));
            auto *enrollRow = new QHBoxLayout;
            enrollRow->addWidget(enroll);
            enrollRow->addStretch();
            enrollLayout->addWidget(enrollTitle);
            enrollLayout->addWidget(enrollText);
            enrollLayout->addLayout(enrollRow);
            diskLayout->addWidget(enrollCard);
            connect(enroll, &QPushButton::clicked, this, [this, enroll] {
                QProcess process;
                process.setProcessChannelMode(QProcess::MergedChannels);
                process.start(QStringLiteral("pkexec"),
                              {QStringLiteral("/usr/libexec/aether-secureboot-enroll")});
                if (!process.waitForStarted(15000)) {
                    QMessageBox::warning(this, tr("Secure Boot enrollment"),
                                         tr("Could not start the enrollment helper."));
                    return;
                }
                process.waitForFinished(180000);
                const QString output = QString::fromLocal8Bit(process.readAll()).trimmed();
                if (process.exitStatus() == QProcess::NormalExit && process.exitCode() == 0 &&
                    output.contains(QStringLiteral("AETHER_SECUREBOOT_ENROLLED"))) {
                    enroll->setEnabled(false);
                    QMessageBox::information(this, tr("Secure Boot enrollment"),
                        tr("Aether's key was enrolled. Reboot the computer, keep Secure Boot enabled, "
                           "then start the installer again to use the signed boot chain."));
                } else {
                    QMessageBox::warning(this, tr("Secure Boot enrollment"),
                        output.isEmpty() ? tr("Enrollment did not complete.") : output);
                }
            });
        } else if (secureBootEnabled() && !aetherKeyEnrolled()) {
            auto *warning = new QLabel(tr(
                "Secure Boot is enabled, but Aether's key is not enrolled. Disable Secure Boot "
                "in firmware, or clear the firmware keys and enroll Aether's key, before installing."));
            warning->setObjectName(QStringLiteral("warning"));
            warning->setWordWrap(true);
            diskLayout->addWidget(warning);
        } else if (secureBootEnabled()) {
            auto *ready = new QLabel(tr(
                "Secure Boot is enabled and Aether's signed boot chain is enrolled. "
                "The installed system will be verified by firmware."));
            ready->setObjectName(QStringLiteral("hint"));
            ready->setWordWrap(true);
            diskLayout->addWidget(ready);
        }
        diskLayout->addStretch();

        auto *accountPage = makePage(accountId, tr("Create your account"),
                                     tr("Your password protects this computer. Use at least 12 characters."));
        auto *accountForm = new QFormLayout(accountPage);
        accountForm->setContentsMargins(10, 6, 10, 6);
        accountForm->setSpacing(14);
        accountForm->setLabelAlignment(Qt::AlignLeft | Qt::AlignVCenter);
        username = new QLineEdit(QStringLiteral("aether"));
        username->setMaxLength(31);
        accountForm->addRow(tr("Account name"), username);
        auto *passwordRow = secretPair(password, passwordConfirm, tr("Password"), tr("Confirm"));
        accountForm->addRow(tr("Password"), passwordRow);
        encrypt = new QCheckBox(tr("Encrypt the system with LUKS2"));
        accountForm->addRow(QString(), encrypt);
        lvm = new QCheckBox(tr("Put the encrypted root in an LVM volume group"));
        lvm->setToolTip(tr("Use LVM inside the LUKS container for the root filesystem."));
        accountForm->addRow(QString(), lvm);
        encryptionNote = new QLabel;
        encryptionNote->setObjectName(QStringLiteral("hint"));
        encryptionNote->setWordWrap(true);
        accountForm->addRow(QString(), encryptionNote);
        storageRow = secretPair(storage, storageConfirm, tr("Storage passphrase"),
                                tr("Confirm passphrase"));
        accountForm->addRow(tr("Storage passphrase"), storageRow);
        recoveryRow = secretPair(recovery, recoveryConfirm, tr("Recovery passphrase"),
                                 tr("Confirm passphrase"));
        accountForm->addRow(tr("Recovery passphrase"), recoveryRow);
        QWidget *storageLabel = accountForm->labelForField(storageRow);
        QWidget *recoveryLabel = accountForm->labelForField(recoveryRow);
        savedRecovery = new QCheckBox(tr("I saved the recovery passphrase somewhere safe"));
        accountForm->addRow(QString(), savedRecovery);
        backup = new QComboBox;
        backup->addItem(tr("Set up after installation"), QString());
        for (const QString &path : backupCandidates()) backup->addItem(path, path);
        auto *backupRow = new QWidget;
        auto *backupLayout = new QHBoxLayout(backupRow);
        backupLayout->setContentsMargins(0, 0, 0, 0);
        backupLayout->setSpacing(8);
        backupLayout->addWidget(backup, 1);
        auto *browse = new QPushButton(tr("Browse…"));
        connect(browse, &QPushButton::clicked, this, [this] {
            const QString directory = QFileDialog::getExistingDirectory(
                this, tr("Choose a backup destination"), QStringLiteral("/mnt"));
            if (directory.isEmpty()) return;
            int index = backup->findData(directory);
            if (index < 0) {
                backup->addItem(directory, directory);
                index = backup->count() - 1;
            }
            backup->setCurrentIndex(index);
        });
        backupLayout->addWidget(browse);
        accountForm->addRow(tr("Backup destination"), backupRow);

        const bool cryptoReady =
            QFileInfo(QStringLiteral("/usr/sbin/cryptsetup")).isExecutable() &&
            QFileInfo(QStringLiteral("/usr/lib/aether-initramfs/encrypted-init")).isExecutable() &&
            QFileInfo(QStringLiteral("/usr/bin/aether-mkinitramfs")).isExecutable();
        const bool lvmReady = QFileInfo(QStringLiteral("/usr/sbin/lvm")).isExecutable();
        if (cryptoReady) {
            encryptionNote->setText(lvmReady
                ? tr("Boot files stay unencrypted in /boot. Keep the recovery passphrase somewhere offline. "
                     "LVM can be enabled for the encrypted root.")
                : tr("Boot files stay unencrypted in /boot. Keep the recovery passphrase somewhere offline. "
                     "LVM support is unavailable because lvm2 is not installed."));
        } else {
            encrypt->setEnabled(false);
            encrypt->setToolTip(tr("Encryption is unavailable because cryptsetup is not installed."));
            encryptionNote->setText(tr(
                "Encryption is unavailable in this live image because cryptsetup and the encryption "
                "initramfs are missing. The installed system will use an unencrypted root filesystem."));
        }
        auto updateCrypto = [this, cryptoReady, lvmReady, storageLabel, recoveryLabel](bool checked) {
            const bool use = checked && cryptoReady;
            storageRow->setVisible(use);
            recoveryRow->setVisible(use);
            savedRecovery->setVisible(use);
            lvm->setVisible(use);
            lvm->setEnabled(use && lvmReady);
            if (!use) lvm->setChecked(false);
            if (storageLabel) storageLabel->setVisible(use);
            if (recoveryLabel) recoveryLabel->setVisible(use);
        };
        connect(encrypt, &QCheckBox::toggled, this, updateCrypto);
        updateCrypto(false);

        auto *reviewPage = makePage(reviewId, tr("Ready to install?"),
                                    tr("Review the summary. The disk or partitions are erased only after you confirm."));
        auto *reviewLayout = new QVBoxLayout(reviewPage);
        reviewLayout->setContentsMargins(10, 4, 10, 6);
        reviewLayout->setSpacing(12);
        reviewWarning = new QLabel;
        reviewWarning->setObjectName(QStringLiteral("warning"));
        reviewWarning->setWordWrap(true);
        reviewWarning->setTextFormat(Qt::RichText);
        reviewLayout->addWidget(reviewWarning);
        review = new QLabel;
        review->setTextFormat(Qt::RichText);
        review->setWordWrap(true);
        review->setObjectName(QStringLiteral("summary"));
        reviewLayout->addWidget(review);
        confirmation = new QLineEdit;
        confirmation->setPlaceholderText(tr("ERASE /dev/sda"));
        reviewLayout->addWidget(confirmation);
        auto *reviewHint = new QLabel(
            tr("Type the exact line shown above. This is the last step before the disk is erased."));
        reviewHint->setObjectName(QStringLiteral("hint"));
        reviewHint->setWordWrap(true);
        reviewLayout->addWidget(reviewHint);
        reviewLayout->addStretch();

        auto *progressPage = makePage(progressId, tr("Installing Aether"),
                                      tr("Warning: the disk or selected partitions are being reformatted. "
                                         "Keep this window open and the computer powered on."));
        auto *progressLayout = new QVBoxLayout(progressPage);
        progressLayout->setContentsMargins(10, 6, 10, 6);
        progressLayout->setSpacing(12);
        status = new QLabel(tr("Waiting to begin."));
        status->setWordWrap(true);
        progress = new QProgressBar;
        progress->setRange(0, 7);
        progress->setValue(0);
        progress->setTextVisible(false);
        details = new QTextEdit;
        details->setReadOnly(true);
        details->setMinimumHeight(90);
        progressLayout->addWidget(status);
        progressLayout->addWidget(progress);
        progressLayout->addWidget(details, 1);

        connect(&process, &QProcess::readyReadStandardOutput, this, [this] {
            pending += process.readAllStandardOutput();
            int end = -1;
            while ((end = pending.indexOf('\n')) >= 0) {
                const QByteArray line = pending.left(end);
                pending.remove(0, end + 1);
                if (line.startsWith("AETHER_PROGRESS ")) {
                    const QJsonObject entry = QJsonDocument::fromJson(line.mid(16)).object();
                    progress->setValue(entry[QStringLiteral("step")].toInt());
                    status->setText(entry[QStringLiteral("message")].toString());
                } else if (line.startsWith("AETHER_ERROR ")) {
                    currentError = QString::fromUtf8(line.mid(13)).trimmed();
                    status->setText(tr("Installation failed: %1").arg(currentError));
                    details->append(QString::fromUtf8(line).toHtmlEscaped());
                } else {
                    details->append(QString::fromUtf8(line).toHtmlEscaped());
                }
            }
        });
        connect(&process, qOverload<int, QProcess::ExitStatus>(&QProcess::finished), this,
                [this](int code, QProcess::ExitStatus state) {
                    running = false;
                    progress->setRange(0, 7);
                    if (code == 0 && state == QProcess::NormalExit) {
                        progress->setValue(7);
                        status->setText(tr(
                            "Aether is installed. Shut down, remove the ISO, then start your new system."));
                    } else if (!currentError.isEmpty()) {
                        status->setText(tr("Installation failed: %1. Do not assume the disk is unchanged "
                                           "if installation had started. Review the details below.")
                                            .arg(currentError));
                    } else {
                        status->setText(tr(
                            "Installation did not complete. Review the details below. Do not assume the "
                            "disk is unchanged if installation had started."));
                    }
                    setButtonText(QWizard::FinishButton, tr("Close"));
                    button(QWizard::FinishButton)->setEnabled(true);
                    button(QWizard::CancelButton)->setEnabled(false);
                });

        paintSidebar(welcomeId);
    }

    void setStartPage(const QString &name) {
        if (name == QStringLiteral("region")) setStartId(regionId);
        else if (name == QStringLiteral("disk")) setStartId(diskId);
        else if (name == QStringLiteral("manual") || name == QStringLiteral("disk-manual")) {
            manualDemo = true;
            if (manualRadio) manualRadio->setChecked(true);
            setStartId(diskId);
        } else if (name == QStringLiteral("review-manual")) {
            manualDemo = true;
            if (manualRadio) manualRadio->setChecked(true);
            loadDemoManual();
            setStartId(reviewId);
        } else if (name == QStringLiteral("account")) setStartId(accountId);
        else if (name == QStringLiteral("review")) setStartId(reviewId);
        else setStartId(welcomeId);
    }

protected:
    void showEvent(QShowEvent *event) override {
        QWizard::showEvent(event);
        if (!m_screenHooked) {
            m_screenHooked = true;
            if (QWindow *handle = windowHandle()) {
                connect(handle, &QWindow::screenChanged, this, [this] { fitToScreen(); });
            }
        }
        fitToScreen();
        // The window frame and the dock area can settle after the first show.
        QTimer::singleShot(0, this, [this] { fitToScreen(); });
        QTimer::singleShot(200, this, [this] { fitToScreen(); });
    }

    void resizeEvent(QResizeEvent *event) override {
        QWizard::resizeEvent(event);
        paintSidebar(currentId() >= 0 ? currentId() : welcomeId);
    }

    bool validateCurrentPage() override {
        const QString error = problem();
        if (!error.isEmpty()) {
            QMessageBox::warning(this, tr("Check your choices"), error);
            return false;
        }
        if (running) return false;
        if (currentId() == reviewId && !confirmReformat()) return false;
        return true;
    }

    void initializePage(int id) override {
        QWizard::initializePage(id);
        if (id == regionId) zoneMap->setZone(selectedZone);
        if (id == diskId) {
            if (manualDemo && manualRadio) manualRadio->setChecked(true);
            if (diskPageVisited) {
                updateManualDiskInfo();
                refreshManualTable();
                updateManualFreeLabel();
            } else {
                diskPageVisited = true;
                refreshDisks();
            }
        }
        if (id == reviewId) {
            updateReview();
            confirmation->clear();
        }
        const bool manual = manualRadio && manualRadio->isChecked();
        setButtonText(QWizard::NextButton,
                      id == reviewId
                          ? (manual ? tr("Format partitions and install") : tr("Erase disk and install"))
                          : tr("Continue"));
        if (id == progressId) install();
        paintSidebar(id);
    }

    void closeEvent(QCloseEvent *event) override {
        if (running) event->ignore();
        else QWizard::closeEvent(event);
    }

    void reject() override {
        if (!running) QWizard::reject();
    }

private:
    // Use the design size when the screen is large enough, and shrink to fit it otherwise.
    // A floating dock is not always part of the work area, so keep a bottom margin
    // when the work area ends at the screen edge. The buttons then stay visible.
    static QRect safeArea(const QRect &available, const QRect &screen) {
        QRect area = available;
        if (screen.bottom() - available.bottom() < 24) {
            area.setBottom(area.bottom() - qMin(80, screen.height() / 6));
        }
        return area.adjusted(6, 6, -6, -6);
    }

    QSize frameExtra() const {
        if (!windowHandle()) return QSize();
        const QMargins margins = windowHandle()->frameMargins();
        return QSize(margins.left() + margins.right(), margins.top() + margins.bottom());
    }

    void watchScreen(QScreen *target) {
        if (target == m_screen) return;
        if (m_screen) disconnect(m_screen, nullptr, this, nullptr);
        m_screen = target;
        if (m_screen) {
            connect(m_screen, &QScreen::availableGeometryChanged, this, [this] { fitToScreen(); });
            connect(m_screen, &QScreen::geometryChanged, this, [this] { fitToScreen(); });
        }
    }

    void fitToScreen() {
        QScreen *target = screen();
        if (!target) target = QGuiApplication::primaryScreen();
        if (!target) return;
        watchScreen(target);
        const QRect area = safeArea(target->availableGeometry(), target->geometry());
        if (area.width() < 320 || area.height() < 240) return;
        // Leave room for the title bar and the border that the desktop adds.
        const QSize frame = frameExtra();
        const int roomWidth = area.width() - frame.width();
        const int roomHeight = area.height() - frame.height();
        if (roomWidth < 320 || roomHeight < 240) return;
        const QSize wanted(qMin(1080, roomWidth), qMin(700, roomHeight));
        if (size() != wanted) resize(wanted);
        // Center the whole window frame inside the safe area.
        const QSize outer(width() + frame.width(), height() + frame.height());
        move(area.x() + (area.width() - outer.width()) / 2,
             area.y() + (area.height() - outer.height()) / 2);
        // Some window managers ignore the request. Move the frame back inside.
        const QRect frameRect = frameGeometry();
        QPoint shift;
        if (frameRect.right() > area.right()) shift.setX(area.right() - frameRect.right());
        if (frameRect.bottom() > area.bottom()) shift.setY(area.bottom() - frameRect.bottom());
        if (frameRect.left() < area.left()) shift.setX(area.left() - frameRect.left());
        if (frameRect.top() < area.top()) shift.setY(area.top() - frameRect.top());
        if (!shift.isNull()) move(pos() + shift);
    }

    QWidget *makePage(int &id, const QString &title, const QString &subtitle) {
        auto *page = new QWizardPage;
        page->setTitle(heading(title));
        page->setSubTitle(muted(subtitle));
        id = addPage(page);
        // Pages scroll instead of forcing the window past a small screen.
        auto *scroll = new QScrollArea(page);
        scroll->setFrameShape(QFrame::NoFrame);
        scroll->setWidgetResizable(true);
        scroll->setBackgroundRole(QPalette::NoRole);
        auto *pageLayout = new QVBoxLayout(page);
        pageLayout->setContentsMargins(0, 0, 0, 0);
        pageLayout->addWidget(scroll);
        auto *content = new QWidget;
        scroll->setWidget(content);
        return content;
    }

    QWidget *secretPair(QLineEdit *&first, QLineEdit *&second, const QString &firstHint,
                        const QString &secondHint) {
        auto *row = new QWidget;
        auto *layout = new QHBoxLayout(row);
        layout->setContentsMargins(0, 0, 0, 0);
        layout->setSpacing(8);
        first = new QLineEdit;
        second = new QLineEdit;
        for (QLineEdit *field : {first, second}) {
            field->setEchoMode(QLineEdit::Password);
            field->setMaxLength(1024);
            field->setInputMethodHints(Qt::ImhSensitiveData | Qt::ImhNoPredictiveText);
        }
        first->setPlaceholderText(firstHint);
        second->setPlaceholderText(secondHint);
        layout->addWidget(first, 1);
        layout->addWidget(second, 1);
        auto *reveal = new QToolButton;
        reveal->setText(QStringLiteral("Show"));
        reveal->setCheckable(true);
        reveal->setCursor(Qt::PointingHandCursor);
        reveal->setObjectName(QStringLiteral("reveal"));
        reveal->setAccessibleName(tr("Show password"));
        connect(reveal, &QToolButton::toggled, this, [first, second, reveal](bool visible) {
            for (QLineEdit *field : {first, second}) {
                field->setEchoMode(visible ? QLineEdit::Normal : QLineEdit::Password);
            }
            reveal->setText(visible ? QStringLiteral("Hide") : QStringLiteral("Show"));
            reveal->setAccessibleName(visible ? QStringLiteral("Hide password")
                                               : QStringLiteral("Show password"));
        });
        layout->addWidget(reveal);
        return row;
    }

    static bool mounted(const QJsonObject &node) {
        for (const auto &point : node[QStringLiteral("mountpoints")].toArray()) {
            if (!point.isNull() && !point.toString().isEmpty()) return true;
        }
        for (const auto &child : node[QStringLiteral("children")].toArray()) {
            if (mounted(child.toObject())) return true;
        }
        return false;
    }

    void refreshDisks() {
        const QString previous = disks->currentData().toString();
        if (manualDemo) {
            loadDemoManual();
            return;
        }
        populatingDisks = true;
        disks->clear();
        diskEntries.clear();
        QProcess list;
        list.start(QStringLiteral("/usr/bin/lsblk"),
                   {QStringLiteral("-J"), QStringLiteral("-b"), QStringLiteral("-o"),
                    QStringLiteral("PATH,SIZE,MODEL,TYPE,RO,MOUNTPOINTS,PTTYPE,START,FSTYPE,PARTTYPE")});
        if (!list.waitForFinished(5000) || list.exitCode() != 0) {
            disks->addItem(tr("Could not read the disk list. Select Refresh to try again."), QString());
            populatingDisks = false;
            reloadManualFromDisk();
            return;
        }
        const QJsonArray entries = QJsonDocument::fromJson(list.readAllStandardOutput())
                                       .object()[QStringLiteral("blockdevices")]
                                       .toArray();
        for (const auto &entry : entries) {
            const QJsonObject disk = entry.toObject();
            const double size = disk[QStringLiteral("size")].toVariant().toDouble();
            if (disk[QStringLiteral("type")].toString() != QStringLiteral("disk") ||
                disk[QStringLiteral("ro")].toVariant().toBool() || mounted(disk) ||
                size < 16.0 * 1024 * 1024 * 1024) {
                continue;
            }
            const QString path = disk[QStringLiteral("path")].toString();
            diskEntries.insert(path, disk);
            disks->addItem(QStringLiteral("%1  ·  %2 GiB  ·  %3")
                               .arg(path)
                               .arg(size / (1024 * 1024 * 1024), 0, 'f', 1)
                               .arg(disk[QStringLiteral("model")].toString().trimmed()),
                           path);
        }
        if (!disks->count()) {
            disks->addItem(tr("No eligible disk. Attach an empty disk of at least 16 GiB."), QString());
        }
        const int previousIndex = disks->findData(previous);
        if (previousIndex >= 0) disks->setCurrentIndex(previousIndex);
        populatingDisks = false;
        reloadManualFromDisk();
    }

    bool firmwareUefi() const {
        return QFileInfo::exists(QStringLiteral("/sys/firmware/efi"));
    }

    bool manualUsesGpt() const {
        if (manualWipeTable) return manualNewTable == QStringLiteral("gpt");
        if (!manualDiskTable.isEmpty()) return manualDiskTable == QStringLiteral("gpt");
        return firmwareUefi();
    }

    QJsonObject selectedDiskInfo() const {
        return diskEntries.value(disks->currentData().toString());
    }

    qint64 manualUsableBytes() const {
        const double total = selectedDiskInfo()[QStringLiteral("size")].toVariant().toDouble();
        return qMax<qint64>(0, static_cast<qint64>(total) - 2 * 1024 * 1024);
    }

    bool manualNeedsImplicitBios() const {
        if (!manualWipeTable || !manualUsesGpt() || firmwareUefi()) return false;
        for (const ManualPartition &row : manualRows) {
            if (row.isNew && row.role == QStringLiteral("bios")) return false;
        }
        return true;
    }

    qint64 manualFreeBytes(int excludeIndex = -1) const {
        if (disks->currentData().toString().isEmpty()) return 0;
        qint64 used = 0;
        for (int index = 0; index < manualRows.size(); ++index) {
            if (index == excludeIndex) continue;
            const ManualPartition &row = manualRows.at(index);
            if (row.isNew) {
                if (row.newSizeMib > 0) used += row.newSizeMib * 1024 * 1024;
            } else if (!row.deleted) {
                used += row.sizeBytes;
            }
        }
        if (manualNeedsImplicitBios()) used += 1024 * 1024;
        return qMax<qint64>(0, manualUsableBytes() - used);
    }

    void reloadManualFromDisk() {
        manualRows.clear();
        manualWipeTable = false;
        manualNewTable.clear();
        manualDiskTable.clear();
        if (manualDemo) return;
        const QString path = disks->currentData().toString();
        if (!path.isEmpty()) {
            const QJsonObject disk = diskEntries.value(path);
            QString table = disk[QStringLiteral("pttype")].toString().toLower();
            if (table == QStringLiteral("dos")) table = QStringLiteral("msdos");
            if (table != QStringLiteral("gpt") && table != QStringLiteral("msdos")) table.clear();
            manualDiskTable = table;
            for (const auto &entry : disk[QStringLiteral("children")].toArray()) {
                const QJsonObject part = entry.toObject();
                if (part[QStringLiteral("type")].toString() != QStringLiteral("part")) continue;
                ManualPartition row;
                row.isNew = false;
                row.device = part[QStringLiteral("path")].toString();
                row.sizeBytes = static_cast<qint64>(part[QStringLiteral("size")].toVariant().toDouble());
                row.startSector = part[QStringLiteral("start")].toVariant().toLongLong();
                row.originalFs = part[QStringLiteral("fstype")].toString();
                row.partType = part[QStringLiteral("parttype")].toString().toLower();
                row.efiType = row.partType == kEfiTypeGuid || row.partType == QStringLiteral("ef");
                manualRows.append(row);
            }
        }
        updateManualDiskInfo();
        refreshManualTable();
        updateManualFreeLabel();
    }

    void loadDemoManual() {
        if (!disks || !manualTable) return;
        populatingDisks = true;
        disks->clear();
        diskEntries.clear();
        disks->addItem(QStringLiteral("/dev/sda  ·  32.0 GiB  ·  VMware Virtual SATA Hard Drive"),
                       QStringLiteral("/dev/sda"));
        QJsonObject demo;
        demo[QStringLiteral("path")] = QStringLiteral("/dev/sda");
        demo[QStringLiteral("size")] = 32.0 * 1024 * 1024 * 1024;
        demo[QStringLiteral("pttype")] = QStringLiteral("gpt");
        demo[QStringLiteral("type")] = QStringLiteral("disk");
        diskEntries.insert(QStringLiteral("/dev/sda"), demo);
        populatingDisks = false;
        manualDiskTable = QStringLiteral("gpt");
        manualWipeTable = false;
        manualNewTable.clear();
        manualRows.clear();
        ManualPartition efi;
        efi.device = QStringLiteral("/dev/sda1");
        efi.sizeBytes = 512LL * 1024 * 1024;
        efi.startSector = 2048;
        efi.originalFs = QStringLiteral("vfat");
        efi.partType = kEfiTypeGuid;
        efi.efiType = true;
        efi.role = QStringLiteral("efi");
        efi.filesystem = QStringLiteral("fat32");
        efi.mountPoint = QStringLiteral("/boot/efi");
        manualRows.append(efi);
        ManualPartition boot;
        boot.device = QStringLiteral("/dev/sda2");
        boot.sizeBytes = 1024LL * 1024 * 1024;
        boot.startSector = 1050624;
        boot.originalFs = QStringLiteral("ext4");
        boot.partType = QStringLiteral("0fc63daf-8483-4772-8e79-3d69d8477de4");
        boot.role = QStringLiteral("linux");
        boot.filesystem = QStringLiteral("ext4");
        boot.mountPoint = QStringLiteral("/boot");
        boot.format = true;
        manualRows.append(boot);
        ManualPartition old;
        old.device = QStringLiteral("/dev/sda3");
        old.sizeBytes = 8LL * 1024 * 1024 * 1024;
        old.startSector = 3147776;
        old.originalFs = QStringLiteral("ext4");
        old.partType = QStringLiteral("0fc63daf-8483-4772-8e79-3d69d8477de4");
        old.deleted = true;
        manualRows.append(old);
        ManualPartition root;
        root.isNew = true;
        root.role = QStringLiteral("linux");
        root.filesystem = QStringLiteral("ext4");
        root.mountPoint = QStringLiteral("/");
        root.format = true;
        root.newSizeMib = -1;
        manualRows.append(root);
        updateManualDiskInfo();
        refreshManualTable();
        updateManualFreeLabel();
    }

    void updateManualDiskInfo() {
        if (!manualDiskInfo) return;
        const QString path = disks->currentData().toString();
        if (path.isEmpty()) {
            manualDiskInfo->setText(tr("Select a disk to edit its partitions."));
            return;
        }
        const double bytes = selectedDiskInfo()[QStringLiteral("size")].toVariant().toDouble();
        QString table;
        if (manualWipeTable) {
            table = tr("new %1 partition table (all existing partitions will be erased)")
                        .arg(manualNewTable.toUpper());
        } else if (manualDiskTable.isEmpty()) {
            table = tr("no partition table");
        } else {
            table = tr("%1 partition table").arg(manualDiskTable.toUpper());
        }
        manualDiskInfo->setText(
            tr("<b>%1</b> · %2 · %3 · %4")
                .arg(path.toHtmlEscaped(), formatSize(bytes), table,
                     firmwareUefi() ? tr("UEFI firmware") : tr("Legacy BIOS firmware")));
    }

    void updateManualFreeLabel() {
        if (!manualFreeLabel) return;
        if (manualRadio && !manualRadio->isChecked()) return;
        const QString path = disks->currentData().toString();
        if (path.isEmpty()) {
            manualFreeLabel->clear();
            return;
        }
        bool hasRemaining = false;
        for (const ManualPartition &row : manualRows) {
            if (row.isNew && row.newSizeMib <= 0) hasRemaining = true;
        }
        const qint64 freeBytes = manualFreeBytes();
        if (hasRemaining) {
            manualFreeLabel->setText(tr("A new partition will use all remaining unallocated space (%1).")
                                         .arg(formatSize(freeBytes)));
        } else {
            manualFreeLabel->setText(tr("Unallocated space: %1").arg(formatSize(freeBytes)));
        }
    }

    void refreshManualTable() {
        if (!manualTable) return;
        manualTable->clearContents();
        manualTable->setRowCount(0);
        int newNumber = 0;
        for (int index = 0; index < manualRows.size(); ++index) {
            const ManualPartition &row = manualRows.at(index);
            if (!row.isNew && row.deleted) continue;
            const int tableRow = manualTable->rowCount();
            manualTable->insertRow(tableRow);
            QString device;
            if (row.isNew) device = tr("New partition %1").arg(++newNumber);
            else device = row.device;
            QString sizeText;
            if (row.isNew) {
                sizeText = row.role == QStringLiteral("bios") ? QStringLiteral("1 MiB")
                    : (row.newSizeMib <= 0 ? tr("Remaining space")
                                           : formatSize(row.newSizeMib * 1024.0 * 1024.0));
            } else {
                sizeText = formatSize(static_cast<double>(row.sizeBytes));
            }
            QString typeText;
            if (row.role.isEmpty()) {
                typeText = row.originalFs.isEmpty() ? tr("Unused") : tr("%1 (unchanged)").arg(row.originalFs);
            } else {
                typeText = roleDescription(row.role, row.filesystem);
            }
            const QString mountText = row.mountPoint.isEmpty() ? QStringLiteral("\u2014") : row.mountPoint;
            const bool willFormat = !row.role.isEmpty() && row.role != QStringLiteral("bios") &&
                                    (row.isNew || row.format);
            const QStringList values{device, sizeText, typeText, mountText,
                                     willFormat ? tr("Yes") : tr("No")};
            for (int column = 0; column < values.size(); ++column) {
                auto *item = new QTableWidgetItem(values.at(column));
                if (column == 0) item->setData(Qt::UserRole, index);
                manualTable->setItem(tableRow, column, item);
            }
        }
        updateManualButtons();
        updateManualFreeLabel();
    }

    void updateManualButtons() {
        if (!manualTable) return;
        const bool hasDisk = !disks->currentData().toString().isEmpty();
        const bool hasSelection = hasDisk && !manualTable->selectionModel()->selectedRows().isEmpty();
        if (manualNewTableButton) {
            manualNewTableButton->setEnabled(hasDisk && (manualRadio ? manualRadio->isChecked() : true));
        }
        if (manualAdd) {
            manualAdd->setEnabled(hasDisk && manualFreeBytes() >= 1024 * 1024 &&
                                  (manualRadio ? manualRadio->isChecked() : true));
        }
        if (manualEdit) manualEdit->setEnabled(hasSelection);
        if (manualDelete) manualDelete->setEnabled(hasSelection);
        if (manualReset) manualReset->setEnabled(hasDisk && (manualRadio ? manualRadio->isChecked() : true));
    }

    int selectedManualRow() const {
        if (!manualTable || !manualTable->selectionModel()) return -1;
        const QModelIndexList rows = manualTable->selectionModel()->selectedRows();
        if (rows.isEmpty()) return -1;
        const QTableWidgetItem *item = manualTable->item(rows.first().row(), 0);
        return item ? item->data(Qt::UserRole).toInt() : -1;
    }

    QStringList manualUsedMounts(int excludeIndex) const {
        QStringList mounts;
        for (int index = 0; index < manualRows.size(); ++index) {
            if (index == excludeIndex) continue;
            const ManualPartition &row = manualRows.at(index);
            if (!row.isNew && row.deleted) continue;
            if (!row.mountPoint.isEmpty()) mounts.append(row.mountPoint);
        }
        return mounts;
    }

    void newPartitionTableDialog() {
        const QString path = disks->currentData().toString();
        if (path.isEmpty()) return;
        QString table;
        if (firmwareUefi()) {
            table = QStringLiteral("gpt");
        } else {
            QMessageBox chooser(this);
            chooser.setIcon(QMessageBox::Question);
            chooser.setWindowTitle(tr("New partition table"));
            chooser.setText(tr("Choose the partition table type for %1.").arg(path));
            QPushButton *gpt = chooser.addButton(tr("GPT"), QMessageBox::ActionRole);
            QPushButton *mbr = chooser.addButton(tr("MBR (DOS)"), QMessageBox::ActionRole);
            QPushButton *cancel = chooser.addButton(tr("Cancel"), QMessageBox::RejectRole);
            chooser.setDefaultButton(cancel);
            chooser.exec();
            if (chooser.clickedButton() == gpt) table = QStringLiteral("gpt");
            else if (chooser.clickedButton() == mbr) table = QStringLiteral("msdos");
            else return;
        }
        QMessageBox warning(this);
        warning.setIcon(QMessageBox::Warning);
        warning.setWindowTitle(tr("Erase the partition table?"));
        warning.setText(tr("Create a new %1 partition table on %2?").arg(table.toUpper(), path));
        warning.setInformativeText(tr("All existing partitions and all data on this disk will be permanently erased "
                                      "when installation starts. This cannot be undone."));
        QPushButton *cancel = warning.addButton(tr("Cancel"), QMessageBox::RejectRole);
        QPushButton *create = warning.addButton(tr("Create new partition table"), QMessageBox::DestructiveRole);
        warning.setDefaultButton(cancel);
        warning.setEscapeButton(cancel);
        warning.exec();
        if (warning.clickedButton() != create) return;
        manualRows.clear();
        manualWipeTable = true;
        manualNewTable = table;
        updateManualDiskInfo();
        refreshManualTable();
        updateManualFreeLabel();
    }

    void addManualPartition() {
        const QString path = disks->currentData().toString();
        if (path.isEmpty()) return;
        const qint64 freeMiB = manualFreeBytes() / (1024 * 1024);
        if (freeMiB < 1) {
            QMessageBox::information(this, tr("No free space"),
                                     tr("There is no unallocated space left on this disk."));
            return;
        }
        ManualPartition initial;
        initial.isNew = true;
        bool hasRemaining = false;
        for (const ManualPartition &row : manualRows) {
            if (row.isNew && row.newSizeMib <= 0) hasRemaining = true;
        }
        if (hasRemaining) initial.newSizeMib = qMin<qint64>(freeMiB, 1024);
        PartitionDialog dialog(initial, firmwareUefi(), manualUsesGpt(), freeMiB,
                               manualUsedMounts(-1), this);
        if (dialog.exec() != QDialog::Accepted) return;
        ManualPartition row = dialog.result();
        manualRows.append(row);
        refreshManualTable();
    }

    void editManualPartition() {
        const int index = selectedManualRow();
        if (index < 0 || index >= manualRows.size()) return;
        const ManualPartition &current = manualRows.at(index);
        qint64 freeMiB;
        if (current.isNew && current.newSizeMib > 0) {
            freeMiB = (manualFreeBytes(index) + current.newSizeMib * 1024 * 1024) / (1024 * 1024);
        } else {
            freeMiB = manualFreeBytes(index) / (1024 * 1024);
        }
        PartitionDialog dialog(current, firmwareUefi(), manualUsesGpt(), qMax<qint64>(1, freeMiB),
                               manualUsedMounts(index), this);
        if (dialog.exec() != QDialog::Accepted) return;
        manualRows[index] = dialog.result();
        refreshManualTable();
    }

    void deleteManualPartition() {
        const int index = selectedManualRow();
        if (index < 0 || index >= manualRows.size()) return;
        if (manualRows.at(index).isNew) {
            manualRows.removeAt(index);
            refreshManualTable();
            return;
        }
        const QString device = manualRows.at(index).device;
        QMessageBox warning(this);
        warning.setIcon(QMessageBox::Warning);
        warning.setWindowTitle(tr("Delete partition?"));
        warning.setText(tr("Delete partition %1?").arg(device));
        warning.setInformativeText(tr("The partition will be removed from the partition table when installation starts. "
                                      "All data on this partition will become inaccessible."));
        QPushButton *cancel = warning.addButton(tr("Cancel"), QMessageBox::RejectRole);
        QPushButton *remove = warning.addButton(tr("Delete partition"), QMessageBox::DestructiveRole);
        warning.setDefaultButton(cancel);
        warning.setEscapeButton(cancel);
        warning.exec();
        if (warning.clickedButton() != remove) return;
        ManualPartition &row = manualRows[index];
        row.deleted = true;
        row.role.clear();
        row.filesystem.clear();
        row.mountPoint.clear();
        row.format = false;
        refreshManualTable();
    }

    QString manualProblem() const {
        int roots = 0, boots = 0, efis = 0;
        const bool uefi = firmwareUefi();
        if (uefi && !manualUsesGpt()) {
            return tr("UEFI installation requires a GPT partition table. "
                      "Create a new GPT partition table first.");
        }
        for (const ManualPartition &row : manualRows) {
            if (row.isNew && row.role.isEmpty()) {
                return tr("Choose a type for each new partition.");
            }
            if (!row.isNew && row.deleted) continue;
            if (row.role.isEmpty()) continue;
            if (row.mountPoint == QStringLiteral("/")) {
                if (!row.isNew && !row.format) {
                    return tr("The root partition must be formatted. Enable Format for %1.").arg(row.device);
                }
                ++roots;
            } else if (row.mountPoint == QStringLiteral("/boot")) {
                if (!row.isNew && !row.format) {
                    return tr("The /boot partition must be formatted. Enable Format for %1.").arg(row.device);
                }
                ++boots;
            } else if (row.mountPoint == QStringLiteral("/boot/efi")) {
                ++efis;
            }
        }
        if (roots != 1) return tr("Choose exactly one partition to format and use as / (root).");
        if (boots > 1) return tr("Only one partition can be mounted at /boot.");
        if (uefi && efis != 1) {
            return tr("UEFI installation needs one FAT32 EFI system partition mounted at /boot/efi.");
        }
        if (!uefi && efis > 0) {
            return tr("An EFI system partition is only used with UEFI firmware. Use legacy BIOS boot instead.");
        }
        for (const ManualPartition &row : manualRows) {
            if (!row.isNew && row.deleted) continue;
            if (row.isNew && row.role == QStringLiteral("bios") && manualUsesGpt() && uefi) {
                return tr("A BIOS boot partition is not used on UEFI firmware.");
            }
        }
        if (!manualWipeTable && manualDiskTable == QStringLiteral("gpt") && !uefi) {
            bool hasBios = false;
            for (const ManualPartition &row : manualRows) {
                if (!row.isNew && row.deleted) continue;
                if (row.role == QStringLiteral("bios") ||
                    (!row.isNew && row.partType.compare(kBiosBootTypeGuid, Qt::CaseInsensitive) == 0)) {
                    hasBios = true;
                }
            }
            if (!hasBios) {
                return tr("Legacy BIOS boot from a GPT disk needs a 1 MiB BIOS boot partition. "
                          "Add a partition and choose 'BIOS boot partition', or create an MBR partition table.");
            }
        }
        qint64 fixedBytes = 0;
        qint64 existingBytes = 0;
        int remainingCount = 0;
        const ManualPartition *remainingRow = nullptr;
        for (const ManualPartition &row : manualRows) {
            if (!row.isNew && row.deleted) continue;
            if (!row.isNew) existingBytes += row.sizeBytes;
            if (row.role.isEmpty()) continue;
            if (row.isNew && row.role == QStringLiteral("bios")) {
                fixedBytes += 1024 * 1024;
                continue;
            }
            const bool formatting = row.isNew || row.role == QStringLiteral("linux") ||
                row.role == QStringLiteral("swap") || (row.role == QStringLiteral("efi") && row.format);
            if (row.role == QStringLiteral("efi") && !row.isNew && !row.format) {
                if (row.originalFs != QStringLiteral("vfat") || !row.efiType) {
                    return tr("The existing partition %1 is not a FAT32 EFI system partition. "
                              "Enable Format for it.").arg(row.device);
                }
                continue;
            }
            if (!formatting) continue;
            const qint64 minimumMib = minimumPartitionMiB(row.role, row.filesystem, row.mountPoint);
            if (row.isNew) {
                if (row.newSizeMib > 0) {
                    if (row.newSizeMib < minimumMib) {
                        return minimumSizeMessage(row.role, row.filesystem, row.mountPoint);
                    }
                    fixedBytes += row.newSizeMib * 1024 * 1024;
                } else {
                    ++remainingCount;
                    remainingRow = &row;
                }
            } else {
                if (row.sizeBytes < minimumMib * 1024 * 1024) {
                    return minimumSizeMessage(row.role, row.filesystem, row.mountPoint);
                }
            }
        }
        const qint64 available = manualUsableBytes() - existingBytes -
            (manualNeedsImplicitBios() ? 1024 * 1024 : 0);
        if (fixedBytes > available) {
            return tr("The new partitions are larger than the unallocated space on the disk.");
        }
        if (remainingCount > 1) {
            return tr("Only one new partition can use all remaining free space.");
        }
        if (remainingRow) {
            const qint64 remainingBytes = available - fixedBytes;
            const qint64 minimumMib = minimumPartitionMiB(remainingRow->role, remainingRow->filesystem,
                                                          remainingRow->mountPoint);
            if (remainingBytes < minimumMib * 1024 * 1024) {
                return minimumSizeMessage(remainingRow->role, remainingRow->filesystem,
                                          remainingRow->mountPoint);
            }
        }
        return {};
    }

    QJsonObject buildManualConfig() const {
        QJsonObject manual;
        QJsonArray existing;
        QJsonArray created;
        if (manualWipeTable) {
            manual[QStringLiteral("table")] = manualNewTable;
            manual[QStringLiteral("wipe_table")] = true;
        } else {
            manual[QStringLiteral("table")] = QStringLiteral("keep");
            manual[QStringLiteral("wipe_table")] = false;
        }
        for (const ManualPartition &row : manualRows) {
            if (row.isNew) {
                QJsonObject part;
                part[QStringLiteral("role")] = row.role;
                part[QStringLiteral("filesystem")] = row.filesystem;
                part[QStringLiteral("mountpoint")] = row.mountPoint;
                if (row.role == QStringLiteral("bios")) {
                    part[QStringLiteral("size_mib")] = 1;
                } else if (row.newSizeMib > 0) {
                    part[QStringLiteral("size_mib")] = row.newSizeMib;
                } else {
                    part[QStringLiteral("size_mib")] = QJsonValue::Null;
                }
                created.append(part);
                continue;
            }
            if (manualWipeTable) continue;
            QJsonObject op;
            op[QStringLiteral("device")] = row.device;
            if (row.deleted) {
                op[QStringLiteral("action")] = QStringLiteral("delete");
            } else if (row.role.isEmpty()) {
                op[QStringLiteral("action")] = QStringLiteral("keep");
            } else if (row.role == QStringLiteral("efi") && !row.format) {
                op[QStringLiteral("action")] = QStringLiteral("keep");
                op[QStringLiteral("mountpoint")] = QStringLiteral("/boot/efi");
            } else if (row.role == QStringLiteral("bios")) {
                op[QStringLiteral("action")] = QStringLiteral("keep");
            } else {
                op[QStringLiteral("action")] = QStringLiteral("format");
                op[QStringLiteral("filesystem")] = row.filesystem;
                op[QStringLiteral("mountpoint")] = row.mountPoint;
            }
            existing.append(op);
        }
        manual[QStringLiteral("existing")] = existing;
        manual[QStringLiteral("new")] = created;
        return manual;
    }

    QStringList formattedTargets() const {
        QStringList list;
        if (manualRadio && manualRadio->isChecked()) {
            for (const ManualPartition &row : manualRows) {
                if (row.isNew) {
                    if (row.role == QStringLiteral("bios")) continue;
                    const QString target = row.mountPoint.isEmpty()
                        ? (row.role == QStringLiteral("swap") ? tr("swap") : tr("unused"))
                        : row.mountPoint;
                    const QString size = row.newSizeMib <= 0 ? tr("remaining space")
                                                             : formatSize(row.newSizeMib * 1024.0 * 1024.0);
                    list << tr("New partition (%1, %2, %3)").arg(size, filesystemLabel(row.filesystem), target);
                } else if (!row.deleted && row.role != QStringLiteral("bios") &&
                           (row.format || row.role == QStringLiteral("linux") ||
                            row.role == QStringLiteral("swap"))) {
                    const QString target = row.mountPoint.isEmpty() ? tr("unused") : row.mountPoint;
                    list << QStringLiteral("%1 (%2, %3)")
                                .arg(row.device, filesystemLabel(row.filesystem), target);
                }
            }
        } else {
            const QString disk = disks->currentData().toString();
            const QJsonObject info = diskEntries.value(disk);
            const double bytes = info[QStringLiteral("size")].toVariant().toDouble();
            list << (bytes > 0 ? QStringLiteral("%1 (%2, entire disk)").arg(disk, formatSize(bytes))
                               : QStringLiteral("%1 (entire disk)").arg(disk));
        }
        return list;
    }

    QStringList deletedTargets() const {
        QStringList list;
        if (manualRadio && manualRadio->isChecked()) {
            for (const ManualPartition &row : manualRows) {
                if (!row.isNew && row.deleted) list << row.device;
            }
        }
        return list;
    }

    bool confirmReformat() {
        const QString disk = disks->currentData().toString();
        const QStringList formatted = formattedTargets();
        const QStringList removed = deletedTargets();
        const bool manual = manualRadio && manualRadio->isChecked();
        QMessageBox box(this);
        box.setIcon(QMessageBox::Warning);
        box.setWindowTitle(tr("Disk is about to be reformatted"));
        if (manual) {
            if (manualWipeTable) {
                box.setText(tr("Warning: the disk is about to be reformatted."));
                QString text = tr("A new %1 partition table will replace the partition table on %2.\n"
                                  "All existing partitions and all data on this disk will be permanently erased.")
                                   .arg(manualNewTable.toUpper(), disk);
                if (!formatted.isEmpty()) {
                    text += tr("\n\nThese new partitions will then be formatted:\n%1")
                                .arg(formatted.join(QStringLiteral("\n")));
                }
                text += tr("\n\nThis cannot be undone.");
                box.setInformativeText(text);
            } else {
                box.setText(tr("Warning: the selected partitions are about to be formatted."));
                QString text = tr("These partitions on %1 will be formatted:\n%2")
                                   .arg(disk, formatted.join(QStringLiteral("\n")));
                if (!removed.isEmpty()) {
                    text += tr("\n\nThese partitions will be deleted:\n%1")
                                .arg(removed.join(QStringLiteral("\n")));
                }
                text += tr("\n\nAll data on the formatted and deleted partitions will be permanently erased. "
                           "This cannot be undone.");
                box.setInformativeText(text);
            }
        } else {
            box.setText(tr("Warning: the disk is about to be reformatted."));
            box.setInformativeText(
                tr("The entire disk %1 will be erased and formatted with a new partition table.\n\n"
                   "All partitions and all data on it will be permanently lost. This cannot be undone.")
                    .arg(disk));
        }
        QPushButton *cancel = box.addButton(tr("Cancel"), QMessageBox::RejectRole);
        QPushButton *proceed = box.addButton(manual ? tr("Format partitions and install")
                                                    : tr("Erase disk and install"),
                                             QMessageBox::DestructiveRole);
        box.setDefaultButton(cancel);
        box.setEscapeButton(cancel);
        box.exec();
        return box.clickedButton() == proceed;
    }

    void selectZone(const QString &zone, bool fromUser = false) {
        if (zone.isEmpty()) return;
        selectedZone = zone;
        syncingZone = true;
        const QList<QListWidgetItem *> matches = zoneList->findItems(zone, Qt::MatchExactly);
        if (!matches.isEmpty()) {
            zoneList->setCurrentItem(matches.first());
            zoneList->scrollToItem(matches.first());
        }
        syncingZone = false;
        zoneMap->setZone(zone);
        zoneLabel->setText(fromUser ? tr("Selected time zone: %1").arg(zone)
                                    : tr("Detected time zone: %1").arg(zone));
    }

    QString problem() const {
        if (currentId() == diskId) {
            if (disks->currentData().toString().isEmpty()) {
                return tr("Select an unmounted, writable disk of at least 16 GiB.");
            }
            if (manualRadio && manualRadio->isChecked()) {
                const QString error = manualProblem();
                if (!error.isEmpty()) return error;
            }
        }
        if (currentId() == accountId) {
            if (!QRegularExpression(QStringLiteral("^[a-z][a-z0-9_-]{0,30}$"))
                     .match(username->text())
                     .hasMatch()) {
                return tr("Use a lowercase account name, starting with a letter.");
            }
            if (password->text().size() < 12 || password->text() != passwordConfirm->text()) {
                return tr("Enter matching passwords of at least twelve characters.");
            }
            if (encrypt->isChecked()) {
                if (storage->text().size() < 12 || recovery->text().size() < 12) {
                    return tr("Use storage and recovery passphrases of at least twelve characters.");
                }
                if (storage->text() == recovery->text()) {
                    return tr("The storage and recovery passphrases must be different.");
                }
                if (storage->text() != storageConfirm->text() ||
                    recovery->text() != recoveryConfirm->text()) {
                    return tr("The passphrases and their confirmations do not match.");
                }
                if (!savedRecovery->isChecked()) {
                    return tr("Confirm that you saved the recovery passphrase.");
                }
            }
        }
        if (currentId() == reviewId) {
            if (secureBootEnabled() && !aetherKeyEnrolled()) {
                return tr("Secure Boot is enabled without Aether's key. Disable Secure Boot "
                          "or clear the firmware keys and enroll Aether's key before installing.");
            }
            if (confirmation->text() !=
                QStringLiteral("ERASE ") + disks->currentData().toString()) {
                return tr("Type the exact confirmation shown above.");
            }
        }
        return {};
    }

    void updateReview() {
        const QString diskValue = disks->currentData().toString();
        const QString disk = diskValue.isEmpty() ? tr("No disk selected") : diskValue;
        const bool manual = manualRadio && manualRadio->isChecked();
        const QString backupChoice = backup->currentData().toString();
        const QString encryptionText =
            encrypt->isChecked()
                ? (lvm->isChecked() ? tr("LUKS2 with LVM (boot files unencrypted)")
                                    : tr("LUKS2 (boot files unencrypted)"))
                : tr("Off");
        const QString backupText =
            backupChoice.isEmpty() ? tr("Set up after installation") : backupChoice;
        QString partitionHtml;
        if (manual) {
            QStringList lines;
            if (manualWipeTable) {
                lines << tr("New %1 partition table (all existing partitions are deleted)")
                             .arg(manualNewTable.toUpper());
            }
            for (const ManualPartition &row : manualRows) {
                if (row.isNew) {
                    const QString sizeText = row.role == QStringLiteral("bios") ? QStringLiteral("1 MiB")
                        : (row.newSizeMib <= 0 ? tr("remaining space")
                                               : formatSize(row.newSizeMib * 1024.0 * 1024.0));
                    const QString target = row.mountPoint.isEmpty()
                        ? (row.role == QStringLiteral("swap") ? tr("swap") : tr("unused"))
                        : row.mountPoint;
                    const QString what = row.role == QStringLiteral("bios")
                        ? tr("BIOS boot partition") : filesystemLabel(row.filesystem);
                    lines << tr("New partition, %1 \u2192 %2 (%3)").arg(sizeText, target, what);
                } else if (row.deleted) {
                    lines << tr("%1 \u2192 delete").arg(row.device);
                } else if (row.role.isEmpty()) {
                    lines << tr("%1 \u2192 keep unchanged").arg(row.device);
                } else {
                    const QString target = row.mountPoint.isEmpty()
                        ? (row.role == QStringLiteral("swap") ? tr("swap") : tr("unused"))
                        : row.mountPoint;
                    const QString what = row.role == QStringLiteral("bios")
                        ? tr("BIOS boot partition") : filesystemLabel(row.filesystem);
                    const bool willFormat = row.role != QStringLiteral("bios") &&
                        (row.format || row.role == QStringLiteral("linux") || row.role == QStringLiteral("swap"));
                    lines << tr("%1 \u2192 %2 (%3, %4)").arg(row.device, target, what,
                                                        willFormat ? tr("format") : tr("keep"));
                }
            }
            QStringList escaped;
            for (const QString &line : lines) escaped << line.toHtmlEscaped();
            partitionHtml = escaped.isEmpty()
                ? tr("Manual partitioning (no partitions selected)").toHtmlEscaped()
                : tr("Manual partitioning:").toHtmlEscaped() + QStringLiteral("<br>") +
                      escaped.join(QStringLiteral("<br>"));
            const QStringList formatted = formattedTargets();
            const QStringList removed = deletedTargets();
            QString warning;
            if (manualWipeTable) {
                warning = tr("<b>Warning:</b> a new %1 partition table will replace the partition table on %2. "
                             "All existing partitions and all data on this disk will be permanently lost.")
                              .arg(manualNewTable.toUpper(), disk.toHtmlEscaped());
                if (!formatted.isEmpty()) {
                    warning += tr(" These new partitions will be formatted: %1.")
                                   .arg(formatted.join(QStringLiteral("; ")).toHtmlEscaped());
                }
                warning += tr(" This cannot be undone.");
            } else {
                warning = tr("<b>Warning:</b> installation will format these partitions on %1: %2.")
                              .arg(disk.toHtmlEscaped(),
                                   formatted.join(QStringLiteral("; ")).toHtmlEscaped());
                if (!removed.isEmpty()) {
                    warning += tr(" These partitions will be deleted: %1.")
                                   .arg(removed.join(QStringLiteral(", ")).toHtmlEscaped());
                }
                warning += tr(" All data on the formatted and deleted partitions will be permanently lost. "
                              "Other partitions are not changed. This cannot be undone.");
            }
            reviewWarning->setText(warning);
        } else {
            partitionHtml = tr("Automatic: new GPT partition table, EFI system partition, /boot and ext4 root "
                               "filling the whole disk").toHtmlEscaped();
            const QJsonObject info = diskEntries.value(diskValue);
            const double bytes = info[QStringLiteral("size")].toVariant().toDouble();
            const QString label = bytes > 0 ? tr("%1 (%2)").arg(disk, formatSize(bytes)) : disk;
            reviewWarning->setText(
                tr("<b>Warning:</b> the entire disk %1 will be erased and reformatted when installation starts. "
                   "All partitions and data on it will be permanently lost. This cannot be undone.")
                    .arg(label.toHtmlEscaped()));
        }
        review->setText(
            tr("<table cellspacing=\"0\" cellpadding=\"5\" width=\"100%\">"
               "<tr><td style=\"color:#687086\">Disk</td><td><b>%1</b><br>"
               "<span style=\"color:#687086\">%2</span></td></tr>"
               "<tr><td style=\"color:#687086\">Time zone</td><td>%3</td></tr>"
               "<tr><td style=\"color:#687086\">Keyboard</td><td>%4</td></tr>"
               "<tr><td style=\"color:#687086\">Account</td><td>%5</td></tr>"
               "<tr><td style=\"color:#687086\">Encryption</td><td>%6</td></tr>"
               "<tr><td style=\"color:#687086\">Backups</td><td>%7</td></tr>"
               "<tr><td style=\"color:#687086\">Secure Boot</td><td>%8</td></tr>"
               "</table>")
                .arg(disk.toHtmlEscaped())
                .arg(partitionHtml)
                .arg(selectedZone.toHtmlEscaped())
                .arg(keyboard->currentText().toHtmlEscaped())
                .arg(username->text().toHtmlEscaped())
                .arg(encryptionText)
                .arg(backupText.toHtmlEscaped())
                .arg(secureBootSummary().toHtmlEscaped()));
        confirmation->setPlaceholderText(QStringLiteral("ERASE ") + diskValue);
    }

    void install() {
        if (started) return;
        started = true;
        if (!QFileInfo::exists(QStringLiteral("/run/initramfs/live/lower/etc/os-release"))) {
            status->setText(tr("Boot the Aether live ISO to install. No disk was changed."));
            button(QWizard::FinishButton)->setEnabled(true);
            return;
        }
        QJsonObject config{
            {QStringLiteral("disk"), disks->currentData().toString()},
            {QStringLiteral("username"), username->text()},
            {QStringLiteral("password"), password->text()},
            {QStringLiteral("encrypt"), encrypt->isChecked()},
            {QStringLiteral("lvm"), encrypt->isChecked() && lvm->isChecked()},
            {QStringLiteral("storage_password"), storage->text()},
            {QStringLiteral("recovery_password"), recovery->text()},
            {QStringLiteral("backup"), backup->currentData().toString()},
            {QStringLiteral("timezone"), selectedZone},
            {QStringLiteral("keyboard"), keyboard->currentData().toString()},
            {QStringLiteral("language"), QStringLiteral("en_US.UTF-8")},
            {QStringLiteral("confirmation"),
             QStringLiteral("ERASE ") + disks->currentData().toString()},
        };
        if (manualRadio && manualRadio->isChecked()) {
            config[QStringLiteral("mode")] = QStringLiteral("manual");
            config[QStringLiteral("manual")] = buildManualConfig();
        } else {
            config[QStringLiteral("mode")] = QStringLiteral("auto");
        }
        currentError.clear();
        running = true;
        button(QWizard::BackButton)->setEnabled(false);
        button(QWizard::CancelButton)->setEnabled(false);
        button(QWizard::FinishButton)->setEnabled(false);
        progress->setRange(0, 0);
        status->setText(tr("Authorizing installation to begin…"));
        process.setProcessChannelMode(QProcess::MergedChannels);
        process.start(QStringLiteral("/usr/bin/pkexec"),
                      {QStringLiteral("/usr/libexec/aether-installer-backend"),
                       QStringLiteral("--graphical")});
        if (!process.waitForStarted(5000)) {
            running = false;
            status->setText(tr("The installation service could not start. No disk was changed."));
            button(QWizard::FinishButton)->setEnabled(true);
            return;
        }
        process.write(QJsonDocument(config).toJson(QJsonDocument::Compact));
        process.closeWriteChannel();
        password->clear();
        passwordConfirm->clear();
        storage->clear();
        storageConfirm->clear();
        recovery->clear();
        recoveryConfirm->clear();
    }

    void paintSidebar(int current) {
        // Small screens give the page the full width instead of a cramped sidebar.
        const bool compact = width() < 900 || height() < 480;
        const int side = 214;
        const int tall = qMax(560, height());
        if (compact) {
            if (m_sideVisible) {
                m_sideVisible = false;
                m_sideHeight = -1;
                m_sideStep = -2;
                setPixmap(QWizard::WatermarkPixmap, QPixmap());
            }
            return;
        }
        if (m_sideVisible && tall == m_sideHeight && current == m_sideStep) return;
        m_sideVisible = true;
        m_sideHeight = tall;
        m_sideStep = current;
        QPixmap pixmap(side, tall);
        pixmap.fill(QColor(QStringLiteral("#111a2e")));
        QPainter painter(&pixmap);
        painter.setRenderHint(QPainter::Antialiasing);
        QLinearGradient gradient(0, 0, side, tall);
        gradient.setColorAt(0.0, QColor(QStringLiteral("#16223c")));
        gradient.setColorAt(1.0, QColor(QStringLiteral("#0c1425")));
        painter.fillRect(pixmap.rect(), gradient);
        QSvgRenderer logo(QStringLiteral("/usr/share/icons/hicolor/scalable/apps/aether-logo.svg"));
        if (logo.isValid()) logo.render(&painter, QRectF(28, 34, 58, 58));
        QFont font = painter.font();
        font.setPointSize(15);
        font.setBold(true);
        painter.setFont(font);
        painter.setPen(Qt::white);
        painter.drawText(QRect(28, 104, 170, 28), QStringLiteral("Aether"));
        font.setPointSize(9);
        font.setBold(false);
        painter.setFont(font);
        painter.setPen(QColor(QStringLiteral("#91a1c4")));
        painter.drawText(QRect(28, 132, 170, 20), QStringLiteral("Linux 0.3"));

        struct Step { int id; const char *label; };
        const Step steps[] = {{regionId, "Region"}, {diskId, "Disk"},
                              {accountId, "Account"}, {reviewId, "Review"}};
        const int top = tall >= 640 ? 224 : 168;
        const int footer = tall - 44;
        const int stepGap = qBound(34, (footer - top - 40) / 4, 58);
        int y = top;
        for (int index = 0; index < 4; ++index) {
            const bool active = current == steps[index].id;
            const bool done = current > steps[index].id;
            painter.setPen(Qt::NoPen);
            painter.setBrush(active ? QColor(QStringLiteral("#5b6cf9"))
                                    : done ? QColor(QStringLiteral("#33456f"))
                                           : QColor(QStringLiteral("#212e4b")));
            painter.drawEllipse(QPointF(43, y + 13), 13, 13);
            font.setPointSize(9);
            font.setBold(true);
            painter.setFont(font);
            painter.setPen(active ? Qt::white : QColor(QStringLiteral("#aebbd8")));
            painter.drawText(QRect(30, y + 1, 26, 26), Qt::AlignCenter,
                             QString::number(index + 1));
            font.setPointSize(11);
            font.setBold(active);
            painter.setFont(font);
            painter.setPen(active ? Qt::white : QColor(QStringLiteral("#98a7c8")));
            painter.drawText(QRect(70, y + 3, 130, 26), Qt::AlignVCenter, steps[index].label);
            y += stepGap;
        }
        painter.setPen(QColor(QStringLiteral("#223052")));
        painter.drawLine(28, footer, 186, footer);
        font.setPointSize(8);
        font.setBold(false);
        painter.setFont(font);
        painter.setPen(QColor(QStringLiteral("#7787a8")));
        painter.drawText(QRect(28, footer + 12, 170, 20), QStringLiteral("aetherlinux.org"));
        setPixmap(QWizard::WatermarkPixmap, pixmap);
    }

    int welcomeId = -1, regionId = -1, diskId = -1, accountId = -1;
    int reviewId = -1, progressId = -1;
    QVector<ZoneInfo> zones;
    TimezoneMap *zoneMap = nullptr;
    QListWidget *zoneList = nullptr;
    QLineEdit *zoneSearch = nullptr;
    QLabel *zoneLabel = nullptr;
    QString selectedZone;
    bool syncingZone = false;
    QComboBox *keyboard = nullptr;
    QComboBox *disks = nullptr;
    QRadioButton *autoRadio = nullptr, *manualRadio = nullptr;
    QWidget *manualPanel = nullptr;
    QLabel *manualDiskInfo = nullptr;
    QLabel *manualFreeLabel = nullptr;
    QTableWidget *manualTable = nullptr;
    QPushButton *manualNewTableButton = nullptr, *manualAdd = nullptr, *manualEdit = nullptr,
                *manualDelete = nullptr, *manualReset = nullptr;
    QVector<ManualPartition> manualRows;
    QHash<QString, QJsonObject> diskEntries;
    QString manualDiskTable, manualNewTable;
    bool manualWipeTable = false;
    bool populatingDisks = false;
    bool manualDemo = false;
    bool diskPageVisited = false;
    QLabel *reviewWarning = nullptr;
    QString currentError;
    QLineEdit *username = nullptr, *password = nullptr, *passwordConfirm = nullptr;
    QLineEdit *storage = nullptr, *storageConfirm = nullptr;
    QLineEdit *recovery = nullptr, *recoveryConfirm = nullptr;
    QCheckBox *encrypt = nullptr, *lvm = nullptr, *savedRecovery = nullptr;
    QLabel *encryptionNote = nullptr;
    QWidget *storageRow = nullptr, *recoveryRow = nullptr;
    QComboBox *backup = nullptr;
    QLabel *review = nullptr, *status = nullptr;
    QProgressBar *progress = nullptr;
    QTextEdit *details = nullptr;
    QLineEdit *confirmation = nullptr;
    QProcess process;
    QByteArray pending;
    bool running = false, started = false;
    QScreen *m_screen = nullptr;
    int m_sideHeight = -1, m_sideStep = -2;
    bool m_sideVisible = false, m_screenHooked = false;
};

#include "main.moc"

int main(int argc, char **argv) {
    QApplication app(argc, argv);
    app.setApplicationName(QStringLiteral("Aether Installer"));
    const QStringList arguments = app.arguments();
    const int flag = arguments.indexOf(QStringLiteral("--screenshot"));
    if (flag > 0 && flag + 2 < arguments.size()) {
        Installer window;
        window.setStartPage(arguments.at(flag + 1));
        window.show();
        app.processEvents();
        window.grab().save(arguments.at(flag + 2));
        return 0;
    }
    if (arguments.contains(QStringLiteral("--welcome"))) {
        QDialog chooser;
        chooser.setWindowTitle(QStringLiteral("Aether Linux 0.3"));
        chooser.setModal(true);
        chooser.setFixedWidth(430);
        chooser.setStyleSheet(QStringLiteral(R"(
            QDialog { background: #f5f7fc; }
            QLabel { color: #1a2133; font-size: 13px; }
            QPushButton { background: #edf0f8; border: 1px solid #d8ddec; border-radius: 9px;
                          padding: 9px 20px; color: #232b3f; font-weight: 500; }
            QPushButton:hover { background: #e3e8f5; }
            QPushButton#install { background: #5b6cf9; border-color: #5b6cf9; color: #ffffff; }
            QPushButton#install:hover { background: #4c5de8; }
        )"));
        auto *chooserLayout = new QVBoxLayout(&chooser);
        chooserLayout->setContentsMargins(30, 28, 30, 24);
        chooserLayout->setSpacing(10);
        auto *logo = new QLabel;
        logo->setPixmap(renderLogo(76));
        logo->setAlignment(Qt::AlignCenter);
        chooserLayout->addWidget(logo, 0, Qt::AlignHCenter);
        auto *title = new QLabel(QStringLiteral(
            "<span style=\"font-size:22px;font-weight:600;color:#151b2c\">Aether Linux 0.3</span>"));
        title->setAlignment(Qt::AlignCenter);
        chooserLayout->addWidget(title);
        auto *body = new QLabel(QStringLiteral("Try Aether without changing this computer, or install it now."));
        body->setWordWrap(true);
        body->setAlignment(Qt::AlignCenter);
        body->setStyleSheet(QStringLiteral("color:#5b6478;font-size:13px;"));
        chooserLayout->addWidget(body);
        chooserLayout->addSpacing(6);
        auto *buttons = new QHBoxLayout;
        buttons->setSpacing(10);
        auto *tryButton = new QPushButton(QStringLiteral("Try Aether"));
        auto *installButton = new QPushButton(QStringLiteral("Install Aether"));
        installButton->setObjectName(QStringLiteral("install"));
        installButton->setDefault(true);
        buttons->addWidget(tryButton);
        buttons->addWidget(installButton);
        chooserLayout->addLayout(buttons);
        bool install = false;
        QObject::connect(tryButton, &QPushButton::clicked, &chooser, &QDialog::reject);
        QObject::connect(installButton, &QPushButton::clicked, &chooser, [&chooser, &install] {
            install = true;
            chooser.accept();
        });
        chooser.exec();
        if (!install) return 0;
        Installer window;
        window.setStartPage(QStringLiteral("region"));
        window.show();
        return app.exec();
    }
    Installer window;
    window.show();
    return app.exec();
}
