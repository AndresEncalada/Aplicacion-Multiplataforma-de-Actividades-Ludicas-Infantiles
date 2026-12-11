extends "res://base_ui.gd"

## Monitor del profesor para el flujo con Raspberry Pi.
## 1. Pide al backend iniciar la actividad (POST /api/sesion/actividad).
## 2. El niño juega en la pantalla HDMI de la Pi; aquí el profesor ve la cámara y los eventos
##    en vivo por /ws/monitor (aciertos, fallos, instrucción actual, estado de la Pi).
## 3. "Detener" para la actividad; la X vuelve al menú de actividades.

const NOMBRES_ACTIVIDAD := {"cuerpo": "Reconocimiento del cuerpo", "pictogramas": "Pictogramas"}
const VERDE := Color(0.28, 0.78, 0.45)
const ROJO_SUAVE := Color(0.93, 0.42, 0.36)

var websocket := WebSocketPeer.new()
var _reconectar_en: float = -1.0
var _saliendo := false
var _actividad: String = ""

var _video: TextureRect
var _lbl_pi: Label
var _lbl_instruccion: Label
var _lbl_aciertos: Label
var _lbl_fallos: Label
var _lbl_progreso: Label
var _log: VBoxContainer
var _btn_accion: Button
var _en_curso := false


func _ready():
	super._ready()
	_actividad = SesionState.actividad_pendiente if SesionState.actividad_pendiente != "" else "cuerpo"
	_construir_ui()
	_conectar_ws()
	_iniciar_actividad()


# ---------------------------------------------------------------------------
# Interfaz
# ---------------------------------------------------------------------------

func _construir_ui():
	var bg = ColorRect.new()
	bg.color = NAVY
	bg.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	add_child(bg)

	var margen = MarginContainer.new()
	margen.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	for lado in ["margin_left", "margin_right", "margin_top", "margin_bottom"]:
		margen.add_theme_constant_override(lado, 24)
	add_child(margen)

	var raiz = VBoxContainer.new()
	raiz.add_theme_constant_override("separation", 16)
	margen.add_child(raiz)

	# Encabezado: título + X
	var header = HBoxContainer.new()
	raiz.add_child(header)
	var titulo = _crear_label(
		str(NOMBRES_ACTIVIDAD.get(_actividad, _actividad)) + " - " + SesionState.obtener_nombre_alumno_activo(),
		34, Color.WHITE, true)
	titulo.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	titulo.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	header.add_child(titulo)
	var btn_x = _crear_btn_x()
	btn_x.pressed.connect(_volver)
	header.add_child(btn_x)

	var cuerpo = HBoxContainer.new()
	cuerpo.size_flags_vertical = Control.SIZE_EXPAND_FILL
	cuerpo.add_theme_constant_override("separation", 20)
	raiz.add_child(cuerpo)

	# Izquierda: vista previa de la cámara de la Pi
	var marco_video = PanelContainer.new()
	marco_video.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	marco_video.size_flags_stretch_ratio = 1.6
	marco_video.add_theme_stylebox_override("panel", _caja(Color(0.04, 0.09, 0.2)))
	cuerpo.add_child(marco_video)
	_video = TextureRect.new()
	_video.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	_video.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
	_video.flip_h = true # como un espejo, igual que lo ve el niño
	marco_video.add_child(_video)

	# Derecha: estado y eventos
	var panel = PanelContainer.new()
	panel.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	panel.add_theme_stylebox_override("panel", _caja(CREMA))
	cuerpo.add_child(panel)
	var info = VBoxContainer.new()
	info.add_theme_constant_override("separation", 12)
	panel.add_child(info)

	_lbl_pi = _crear_label("Pantalla del niño: comprobando...", 20, NAVY, false)
	_lbl_pi.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	info.add_child(_lbl_pi)

	_lbl_instruccion = _crear_label("Iniciando actividad...", 26, NAVY, true)
	_lbl_instruccion.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	info.add_child(_lbl_instruccion)

	var contadores = HBoxContainer.new()
	contadores.add_theme_constant_override("separation", 12)
	info.add_child(contadores)
	_lbl_aciertos = _crear_contador(contadores, "Aciertos", VERDE)
	_lbl_fallos = _crear_contador(contadores, "Fallos", ROJO_SUAVE)
	_lbl_progreso = _crear_contador(contadores, "Progreso", TURQUESA)

	info.add_child(_crear_label("Últimos eventos", 20, NAVY, true))
	var scroll = ScrollContainer.new()
	scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	info.add_child(scroll)
	_log = VBoxContainer.new()
	_log.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	scroll.add_child(_log)

	_btn_accion = _crear_boton_accion("Detener actividad", MANDARINA)
	_btn_accion.pressed.connect(_on_btn_accion)
	info.add_child(_btn_accion)


func _caja(color: Color) -> StyleBoxFlat:
	var sb = StyleBoxFlat.new()
	sb.bg_color = color
	sb.set_corner_radius_all(22)
	sb.set_content_margin_all(18)
	return sb


func _crear_contador(padre: HBoxContainer, titulo: String, color: Color) -> Label:
	var caja = PanelContainer.new()
	caja.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	caja.add_theme_stylebox_override("panel", _caja(color))
	padre.add_child(caja)
	var v = VBoxContainer.new()
	caja.add_child(v)
	var t = _crear_label(titulo, 16, Color.WHITE, false)
	t.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	v.add_child(t)
	var valor = _crear_label("0", 34, Color.WHITE, true)
	valor.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	v.add_child(valor)
	return valor


func _crear_boton_accion(texto: String, color: Color) -> Button:
	var btn = Button.new()
	btn.text = texto
	btn.custom_minimum_size = Vector2(0, 80)
	btn.add_theme_font_size_override("font_size", 24)
	if _font: btn.add_theme_font_override("font", _font)
	var n = _caja(color)
	n.border_width_bottom = 6
	n.border_color = color.darkened(0.28)
	btn.add_theme_stylebox_override("normal", n)
	btn.add_theme_stylebox_override("hover", n)
	var p = _caja(color.darkened(0.1))
	btn.add_theme_stylebox_override("pressed", p)
	for c in ["font_color", "font_hover_color", "font_pressed_color"]:
		btn.add_theme_color_override(c, Color.WHITE)
	return btn


func _agregar_log(texto: String, color: Color = NAVY) -> void:
	var hora = Time.get_time_string_from_system().substr(0, 5)
	var lbl = _crear_label(hora + "  " + texto, 17, color, false)
	lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_log.add_child(lbl)
	_log.move_child(lbl, 0)
	while _log.get_child_count() > 30:
		var viejo = _log.get_child(_log.get_child_count() - 1)
		_log.remove_child(viejo)
		viejo.queue_free()


# ---------------------------------------------------------------------------
# HTTP: iniciar / detener actividad
# ---------------------------------------------------------------------------

func _post(url: String, body: Dictionary, al_terminar: Callable) -> void:
	var http = HTTPRequest.new()
	add_child(http)
	http.request_completed.connect(func(_r, codigo, _h, cuerpo_resp):
		http.queue_free()
		var data = JSON.parse_string(cuerpo_resp.get_string_from_utf8())
		al_terminar.call(codigo, data if data is Dictionary else {})
	)
	if http.request(url, SesionState.obtener_headers_json(true), HTTPClient.METHOD_POST, JSON.stringify(body)) != OK:
		http.queue_free()
		al_terminar.call(0, {})


func _iniciar_actividad() -> void:
	_post(Config.HTTP_SESION_ACTIVIDAD, {"actividad": _actividad}, func(codigo, data):
		if codigo == 200:
			_en_curso = true
			_btn_accion.text = "Detener actividad"
			_agregar_log("Actividad enviada a la pantalla del niño")
		else:
			_lbl_instruccion.text = "No se pudo iniciar: " + str(data.get("detail", "verifique la conexión con el servidor"))
	)


func _on_btn_accion() -> void:
	if _sfx_click: _sfx_click.play()
	if _en_curso:
		_post(Config.HTTP_SESION_ACTIVIDAD_DETENER, {}, func(_c, _d):
			_en_curso = false
			_btn_accion.text = "Reiniciar actividad"
		)
	else:
		_iniciar_actividad()


func _volver() -> void:
	if _saliendo: return
	_saliendo = true
	if _sfx_cerrar: _sfx_cerrar.play()
	SesionState.actividad_pendiente = ""
	websocket.close()
	_post(Config.HTTP_SESION_ACTIVIDAD_DETENER, {}, func(_c, _d):
		get_tree().change_scene_to_file("res://menu_actividades.tscn")
	)


# ---------------------------------------------------------------------------
# WebSocket /ws/monitor
# ---------------------------------------------------------------------------

func _conectar_ws() -> void:
	websocket = WebSocketPeer.new()
	websocket.inbound_buffer_size = 1 << 21 # frames JPEG de vista previa
	if SesionState.jwt_token != "":
		websocket.handshake_headers = PackedStringArray(["Authorization: Bearer " + SesionState.jwt_token])
	if websocket.connect_to_url(Config.WS_MONITOR) != OK:
		_reconectar_en = 3.0


func _process(delta):
	if _reconectar_en > 0.0:
		_reconectar_en -= delta
		if _reconectar_en <= 0.0:
			_conectar_ws()
		return

	websocket.poll()
	var estado = websocket.get_ready_state()
	if estado == WebSocketPeer.STATE_OPEN:
		while websocket.get_available_packet_count() > 0:
			var paquete = websocket.get_packet()
			if paquete.size() > 2 and paquete[0] == 0xFF and paquete[1] == 0xD8:
				_actualizar_video(paquete)
			else:
				var data = JSON.parse_string(paquete.get_string_from_utf8())
				if data is Dictionary:
					_procesar_evento(data)
	elif estado == WebSocketPeer.STATE_CLOSED and not _saliendo:
		_lbl_pi.text = "Sin conexión con el servidor. Reintentando..."
		_reconectar_en = 3.0


func _actualizar_video(bytes: PackedByteArray) -> void:
	var img = Image.new()
	if img.load_jpg_from_buffer(bytes) != OK:
		return
	if _video.texture == null:
		_video.texture = ImageTexture.create_from_image(img)
	else:
		(_video.texture as ImageTexture).update(img)


func _procesar_evento(d: Dictionary) -> void:
	var evento: String = str(d.get("evento", ""))
	var mensaje: String = str(d.get("mensaje", ""))
	if d.has("aciertos") and d.get("aciertos") != null:
		_lbl_aciertos.text = str(d.get("aciertos"))
		_lbl_fallos.text = str(d.get("fallos"))
		var prog = str(d.get("progreso", ""))
		_lbl_progreso.text = prog if prog != "" else "-"

	match evento:
		"estado":
			var pi: Dictionary = d.get("pi", {})
			_mostrar_estado_pi(bool(pi.get("conectada", false)), pi.get("bateria", {}))
		"pi_conectada":
			_mostrar_estado_pi(true, {})
			_agregar_log("Pantalla del niño conectada", VERDE.darkened(0.3))
		"pi_desconectada":
			_mostrar_estado_pi(false, {})
			_agregar_log("Pantalla del niño desconectada", ROJO_SUAVE.darkened(0.3))
		"bateria_pi":
			_mostrar_estado_pi(true, d)
		"instruccion":
			_lbl_instruccion.text = mensaje
		"acierto":
			_agregar_log("Acierto: " + mensaje + " (" + str(d.get("indicador", "")) + ")", VERDE.darkened(0.3))
		"fallo":
			_agregar_log("Fallo: " + mensaje, ROJO_SUAVE.darkened(0.3))
		"pictograma_incorrecto":
			_agregar_log("Pista: " + mensaje)
		"actividad_terminada":
			_en_curso = false
			_btn_accion.text = "Repetir actividad"
			_lbl_instruccion.text = "¡Actividad terminada!"
			_agregar_log("Actividad terminada", VERDE.darkened(0.3))
		"actividad_detenida":
			_en_curso = false
			_btn_accion.text = "Reiniciar actividad"
			_lbl_instruccion.text = "Actividad detenida"
		"sin_video":
			_lbl_instruccion.text = mensaje
		"sensor_peluche":
			_agregar_log("Toque en el peluche: " + str(d.get("dato", "")))
		_:
			if mensaje != "":
				_lbl_instruccion.text = mensaje


func _mostrar_estado_pi(conectada: bool, bateria) -> void:
	var texto = "Pantalla del niño: " + ("conectada" if conectada else "NO conectada - revise la Raspberry Pi")
	if bateria is Dictionary and bateria.get("pct") != null:
		texto += "  ·  Batería " + str(bateria.get("pct")) + "%"
	_lbl_pi.text = texto
	_lbl_pi.add_theme_color_override("font_color", VERDE.darkened(0.35) if conectada else ROJO_SUAVE.darkened(0.2))
