import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import RinUI
import ClassWidgets.Plugins

PluginPage {
    id: root
    pluginId: "com.hpdnya.cc"
    title: qsTr("集控")

    property bool paired: false
    property string organizationName: ""
    property string groupName: ""
    property string lastSyncTime: ""
    property string lastError: ""
    property string syncState: "ready"
    property string syncMessage: qsTr("就绪")

    Component.onCompleted: refreshState()

    Connections {
        target: backend
        function onConfigChanged() { refreshState() }
        function onSyncStatusChanged(status, message) {
            syncState = status
            syncMessage = message
        }
        function onPairResult(success, message) {
            if (!success) {
                floatLayer.createInfoBar({
                    title: qsTr("NO"),
                    text: qsTr("配对失败：") + message,
                    severity: Severity.Error,
                    timeout: 5000,
                })
            }
        }
    }

    function refreshState() {
        if (!backend) return
        paired = backend.isPaired()
        organizationName = backend.getOrganizationName()
        groupName = backend.getGroupName()
        lastSyncTime = backend.getLastSyncTime()
        lastError = backend.getLastError()
        if (!paired && !serverUrlField.text) {
            const savedServerUrl = backend.getServerUrl()
            if (savedServerUrl) serverUrlField.text = savedServerUrl
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 12

        Text {
            text: qsTr("连接")
            typography: Typography.BodyStrong
        }

        SettingCard {
            Layout.fillWidth: true
            icon.name: paired ? "ic_fluent_cloud_checkmark_20_regular" : "ic_fluent_cloud_dismiss_20_regular"
            title: paired ? qsTr("已由 %1 管理").arg(organizationName) : qsTr("未配对")
            description: paired
                ? qsTr("分组：%1\n状态：%2").arg(groupName).arg(syncMessage)
                : qsTr("输入服务器地址和一次性配对码")

            RowLayout {
                spacing: 8
                Button {
                    visible: paired
                    icon.name: "ic_fluent_arrow_sync_20_regular"
                    text: qsTr("立即同步")
                    enabled: syncState !== "syncing"
                    onClicked: backend.doSync()
                }
                Button {
                    visible: paired
                    icon.name: "ic_fluent_plug_disconnected_20_regular"
                    text: qsTr("解除绑定")
                    enabled: syncState !== "syncing"
                    onClicked: backend.doUnpair()
                }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            visible: !paired
            spacing: 8

            SettingItem {
                Layout.fillWidth: true
                title: qsTr("服务器地址")
                description: qsTr("生产环境应使用 HTTPS")
                TextField {
                    id: serverUrlField
                    Layout.preferredWidth: 300
                    placeholderText: "https://cc.example.edu"
                }
            }

            SettingItem {
                Layout.fillWidth: true
                title: qsTr("设备名称")
                description: qsTr("例如：高一（1）班")
                TextField {
                    id: deviceNameField
                    Layout.preferredWidth: 300
                }
            }

            SettingItem {
                Layout.fillWidth: true
                title: qsTr("一次性配对码")
                TextField {
                    id: pairingCodeField
                    Layout.preferredWidth: 220
                    maximumLength: 64
                    onTextChanged: {
                        const upper = text.toUpperCase()
                        if (upper !== text) text = upper
                    }
                }
            }

            Button {
                Layout.alignment: Qt.AlignRight
                icon.name: "ic_fluent_plug_connected_20_regular"
                text: qsTr("配对")
                enabled: serverUrlField.text.length > 0
                    && pairingCodeField.text.length >= 6
                    && syncState !== "syncing"
                onClicked: backend.doPair(
                    serverUrlField.text.trim(),
                    pairingCodeField.text.trim(),
                    deviceNameField.text.trim()
                )
            }
        }

        Text {
            visible: paired
            text: qsTr("最近同步")
            typography: Typography.BodyStrong
        }

        SettingCard {
            visible: paired
            Layout.fillWidth: true
            icon.name: "ic_fluent_history_20_regular"
            title: lastSyncTime.length > 0 ? lastSyncTime : qsTr("尚未完成同步")
            description: lastError.length > 0 ? lastError : qsTr("终端每 10 秒检查一次更新")
        }
    }
}
