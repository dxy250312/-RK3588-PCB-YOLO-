// Persistent JSON-lines bridge between the GTK application and Arduino.

namespace PcbInspector {

public class ConveyorBridgeService : Object {

    private Subprocess? process;
    private DataOutputStream? command_stream;
    private DataInputStream? event_stream;
    private bool stopping = false;

    public int64 current_board_id { get; private set; default = 0; }
    public string controller_state { get; private set; default = "DISCONNECTED"; }

    public signal void bridge_ready (string sensor_source);
    public signal void board_arrived (int64 board_id);
    public signal void manual_wait_recovered (int64 board_id);
    public signal void sensor_cleared ();
    public signal void state_changed (string state);
    public signal void command_acknowledged (string command, string result);
    public signal void bridge_fault (string message);

    public bool start () {
        if (process != null) {
            return true;
        }

        try {
            string[] argv = {
                "python3",
                Config.CONVEYOR_BRIDGE_SCRIPT,
                "--serial", Config.get_conveyor_serial_device (),
                "--baudrate", Config.CONVEYOR_BAUDRATE.to_string (),
                "--sensor-source", Config.get_conveyor_sensor_source (),
                "--gpio-value", Config.PHOTOELECTRIC_GPIO_VALUE,
                "--gpio-active-level", Config.PHOTOELECTRIC_ACTIVE_LEVEL.to_string (),
                "--heartbeat-ms", Config.CONVEYOR_HEARTBEAT_MS.to_string ()
            };

            var launcher = new SubprocessLauncher (
                SubprocessFlags.STDIN_PIPE | SubprocessFlags.STDOUT_PIPE
            );
            var child = launcher.spawnv (argv);
            var child_stdin = child.get_stdin_pipe ();
            var child_stdout = child.get_stdout_pipe ();
            if (child_stdin == null || child_stdout == null) {
                throw new IOError.FAILED ("无法建立传送带桥输入输出管道");
            }
            process = child;
            command_stream = new DataOutputStream (child_stdin);
            event_stream = new DataInputStream (child_stdout);
            stopping = false;
            read_next_event.begin ();
            return true;
        } catch (Error e) {
            bridge_fault ("启动传送带串口桥失败: %s".printf (e.message));
            process = null;
            command_stream = null;
            event_stream = null;
            return false;
        }
    }

    public void shutdown () {
        if (process == null) {
            return;
        }
        stopping = true;
        send_json ("{\"cmd\":\"shutdown\"}");
        try {
            var stream = command_stream;
            if (stream != null) {
                stream.close ();
            }
        } catch (Error e) {
            warning ("关闭传送带桥输入流失败: %s", e.message);
        }
        process = null;
        command_stream = null;
        event_stream = null;
        controller_state = "DISCONNECTED";
    }

    public bool run_belt () {
        return send_json ("{\"cmd\":\"start\"}");
    }

    public bool stop_belt () {
        return send_json ("{\"cmd\":\"stop\"}");
    }

    public bool set_speed (int pwm) {
        return send_json ("{\"cmd\":\"set_speed\",\"speed\":%d}".printf (pwm));
    }

    public bool submit_result (bool has_defect) {
        if (current_board_id <= 0) {
            bridge_fault ("没有待处理的板件ID，拒绝发送检测结果");
            return false;
        }
        return send_json (
            "{\"cmd\":\"result\",\"board_id\":%lld,\"result\":\"%s\"}".printf (
                current_board_id,
                has_defect ? "NG" : "OK"
            )
        );
    }

    public bool release_current_board () {
        if (current_board_id <= 0) {
            bridge_fault ("没有待人工放行的板件ID");
            return false;
        }
        return send_json (
            "{\"cmd\":\"release\",\"board_id\":%lld}".printf (current_board_id)
        );
    }

    public bool reset_fault () {
        return send_json ("{\"cmd\":\"reset_fault\"}");
    }

    private bool send_json (string json) {
        var stream = command_stream;
        if (stream == null) {
            bridge_fault ("传送带串口桥尚未连接");
            return false;
        }
        try {
            stream.put_string (json + "\n");
            stream.flush ();
            return true;
        } catch (Error e) {
            bridge_fault ("发送传送带命令失败: %s".printf (e.message));
            return false;
        }
    }

    private async void read_next_event () {
        var stream = event_stream;
        if (stream == null) {
            return;
        }
        try {
            size_t length = 0;
            string? line = yield stream.read_line_async (
                Priority.DEFAULT,
                null,
                out length
            );
            if (line == null) {
                if (!stopping) {
                    bridge_fault ("传送带串口桥已退出，电机应保持安全停止");
                }
                return;
            }
            handle_event (line);
            read_next_event.begin ();
        } catch (Error e) {
            if (!stopping) {
                bridge_fault ("读取传送带事件失败: %s".printf (e.message));
            }
        }
    }

    private void handle_event (string line) {
        try {
            var parser = new Json.Parser ();
            parser.load_from_data (line);
            var root = parser.get_root ();
            if (root == null || root.get_node_type () != Json.NodeType.OBJECT) {
                throw new IOError.INVALID_DATA ("桥输出不是JSON对象");
            }
            var obj = root.get_object ();
            string event_type = get_string (obj, "type", "");

            switch (event_type) {
                case "bridge_ready":
                    bridge_ready (get_string (obj, "sensor_source", "unknown"));
                    break;
                case "arrived":
                    current_board_id = obj.get_int_member ("board_id");
                    board_arrived (current_board_id);
                    break;
                case "manual_wait":
                    current_board_id = obj.get_int_member ("board_id");
                    controller_state = "WAIT_MANUAL";
                    manual_wait_recovered (current_board_id);
                    break;
                case "sensor_clear":
                    sensor_cleared ();
                    break;
                case "state":
                    controller_state = get_string (obj, "state", "UNKNOWN");
                    state_changed (controller_state);
                    break;
                case "ack":
                    command_acknowledged (
                        get_string (obj, "command", "unknown"),
                        get_string (obj, "result", "unknown")
                    );
                    break;
                case "fault":
                case "startup_error":
                case "command_error":
                case "ui_command_error":
                case "protocol_error":
                    bridge_fault (
                        get_string (
                            obj,
                            "message",
                            get_string (obj, "reason", "传送带控制异常")
                        )
                    );
                    break;
                default:
                    message ("传送带桥事件: %s", line);
                    break;
            }
        } catch (Error e) {
            bridge_fault ("解析传送带桥事件失败: %s".printf (e.message));
        }
    }

    private string get_string (Json.Object obj, string key, string fallback) {
        return obj.has_member (key) ? obj.get_string_member (key) : fallback;
    }
}

} // namespace PcbInspector
