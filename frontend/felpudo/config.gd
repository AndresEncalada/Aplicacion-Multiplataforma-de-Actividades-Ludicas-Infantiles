extends Node

## Configuración central del servidor.
## Lee el host desde `user://server.cfg` (sección [server], clave `host`) para poder cambiar
## de IP en producción sin recompilar Godot. Si el archivo no existe, usa "127.0.0.1:8000".

const CFG_PATH := "user://server.cfg"
const DEFAULT_SERVER_HOST := "127.0.0.1:8000"

var SERVER_HOST: String = DEFAULT_SERVER_HOST
var HTTP_BASE: String = ""

# WebSockets de Actividades Interactivas
var WS_CUERPO: String = ""
var WS_PICTOGRAMAS: String = ""

# Endpoints de Control de Cámara y Juego
var HTTP_REINICIAR: String = ""
var HTTP_LIBERAR_CAMARA: String = ""

# Endpoints de Seguridad OAuth2/JWT, Alumnos, Sesiones, Estadísticas y Reportes
var HTTP_ESTADO: String = ""
var HTTP_LOGIN: String = ""
var HTTP_ALUMNOS: String = ""
var HTTP_SESION_INICIAR: String = ""
var HTTP_SESION_FIN: String = ""
var HTTP_ESTADISTICAS: String = ""
var HTTP_REPORTE_HTML: String = ""

# Pantalla HDMI del niño en la Raspberry Pi (nuevo flujo)
## true  -> las tarjetas de actividad abren el monitor del profesor y el niño juega en la pantalla de la Pi
## false -> modo heredado: el juego se muestra en esta misma tablet con la cámara del servidor
var USAR_PANTALLA_PI: bool = true
var WS_MONITOR: String = ""
var HTTP_SESION_ACTIVIDAD: String = ""
var HTTP_SESION_ACTIVIDAD_DETENER: String = ""
var HTTP_PI_ESTADO: String = ""


func _init() -> void:
	_cargar_host_desde_archivo()
	aplicar_host(SERVER_HOST)


func _cargar_host_desde_archivo() -> void:
	var cfg := ConfigFile.new()
	if cfg.load(CFG_PATH) == OK:
		var host_guardado := str(cfg.get_value("server", "host", DEFAULT_SERVER_HOST)).strip_edges()
		if host_guardado != "":
			SERVER_HOST = host_guardado
		USAR_PANTALLA_PI = bool(cfg.get_value("server", "pantalla_pi", true))


func guardar_host(nuevo_host: String) -> void:
	var limpio := nuevo_host.strip_edges()
	if limpio == "":
		return
	aplicar_host(limpio)
	var cfg := ConfigFile.new()
	cfg.set_value("server", "host", limpio)
	cfg.save(CFG_PATH)


func aplicar_host(host: String) -> void:
	SERVER_HOST = host
	HTTP_BASE = "http://" + SERVER_HOST

	WS_CUERPO      = "ws://" + SERVER_HOST + "/ws"
	WS_PICTOGRAMAS = "ws://" + SERVER_HOST + "/ws_pictogramas"

	HTTP_REINICIAR      = HTTP_BASE + "/reiniciar"
	HTTP_LIBERAR_CAMARA = HTTP_BASE + "/liberar_camara"

	HTTP_ESTADO         = HTTP_BASE + "/api/estado"
	HTTP_LOGIN          = HTTP_BASE + "/api/auth/login"
	HTTP_ALUMNOS        = HTTP_BASE + "/api/alumnos"
	HTTP_SESION_INICIAR = HTTP_BASE + "/api/sesion/iniciar"
	HTTP_SESION_FIN     = HTTP_BASE + "/api/sesion/finalizar"
	HTTP_ESTADISTICAS   = HTTP_BASE + "/api/estadisticas/alumno/"
	HTTP_REPORTE_HTML   = HTTP_BASE + "/api/reportes/alumno/"

	WS_MONITOR                    = "ws://" + SERVER_HOST + "/ws/monitor?video=1"
	HTTP_SESION_ACTIVIDAD         = HTTP_BASE + "/api/sesion/actividad"
	HTTP_SESION_ACTIVIDAD_DETENER = HTTP_BASE + "/api/sesion/actividad/detener"
	HTTP_PI_ESTADO                = HTTP_BASE + "/api/pi/estado"
