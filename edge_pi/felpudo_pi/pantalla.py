"""
Pantallas del niño en el monitor HDMI (pygame, sin escritorio: usa KMS/DRM en Pi OS Lite).

Escenas que el backend puede pedir (campo "escena"):
  espera            Felpudo saluda; esperando a que el profe inicie
  instruccion       orden grande + pictograma opcional + progreso + barra de tiempo + espejo
  pista             igual que instrucción, con tono de ayuda (mostró otro pictograma)
  cuenta_regresiva  3, 2, 1...
  celebracion       acierto: confeti + Felpudo feliz
  animo             fallo / tiempo agotado: mensaje amable (nunca rojo ni castigo)
  fin               actividad terminada: estrellas + resumen
  (conectando)      interna: sin conexión con el backend
Campos opcionales: texto, subtitulo, imagen_local, progreso "3/10", tiempo_limite (s),
duracion (s), aciertos, total, icono.
"""
import math
import queue
import random
import time
from typing import Any, Dict, List, Optional, Tuple

import pygame

Color = Tuple[int, int, int]

FONDOS: Dict[str, Tuple[Color, Color]] = {
    "conectando": ((70, 90, 120), (40, 55, 80)),
    "espera": ((142, 197, 252), (224, 195, 252)),
    "instruccion": ((255, 244, 214), (255, 214, 165)),
    "pista": ((214, 240, 255), (190, 215, 255)),
    "cuenta_regresiva": ((120, 215, 210), (60, 170, 200)),
    "celebracion": ((255, 236, 120), (255, 170, 80)),
    "animo": ((205, 200, 255), (170, 190, 245)),
    "fin": ((150, 110, 230), (255, 190, 120)),
}
TEXTO_OSCURO: Color = (40, 45, 80)
BLANCO: Color = (255, 255, 255)
MARRON: Color = (160, 103, 59)
MARRON_CLARO: Color = (232, 195, 158)
CONFETI: List[Color] = [(255, 87, 87), (255, 196, 0), (72, 199, 116), (64, 156, 255), (186, 104, 255), (255, 128, 192)]
ESCENAS_CON_ESPEJO = {"instruccion", "pista", "cuenta_regresiva"}


class Pantalla:
    def __init__(self, cfg, camara, cola_ui: "queue.Queue[Dict[str, Any]]"):
        self.cfg = cfg
        self.camara = camara
        self.cola = cola_ui
        self.activo = True
        self.conectado = False
        self.escena: Dict[str, Any] = {"escena": "conectando", "texto": "Conectando con Felpudo..."}
        self.t0 = time.monotonic()
        self._fondos: Dict[Tuple[str, Tuple[int, int]], pygame.Surface] = {}
        self._textos: Dict[Tuple[str, int, Color], pygame.Surface] = {}
        self._fuentes: Dict[int, pygame.font.Font] = {}
        self._imagenes: Dict[Tuple[str, int, int], Optional[pygame.Surface]] = {}
        self._particulas: List[List[float]] = []

    # ------------------------------------------------------------------
    def iniciar(self) -> Tuple[int, int]:
        pygame.display.init()
        pygame.font.init()
        if self.cfg.pantalla_completa:
            self.pantalla = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        else:
            self.pantalla = pygame.display.set_mode((self.cfg.ventana_ancho, self.cfg.ventana_alto))
        pygame.display.set_caption("Felpudo")
        pygame.mouse.set_visible(False)
        self.W, self.H = self.pantalla.get_size()
        self.reloj = pygame.time.Clock()
        print(f"[Pantalla] {self.W}x{self.H} {'pantalla completa' if self.cfg.pantalla_completa else 'ventana'}")
        return self.W, self.H

    def ejecutar(self) -> None:
        while self.activo:
            for ev in pygame.event.get():
                if ev.type == pygame.QUIT:
                    self.activo = False
                elif ev.type == pygame.KEYDOWN and (
                    ev.key == pygame.K_ESCAPE or (ev.key == pygame.K_q and ev.mod & pygame.KMOD_CTRL)
                ):
                    self.activo = False
            self._procesar_cola()
            self._dibujar()
            pygame.display.flip()
            self.reloj.tick(self.cfg.fps_pantalla)
        pygame.quit()

    def _procesar_cola(self) -> None:
        while True:
            try:
                msg = self.cola.get_nowait()
            except queue.Empty:
                return
            tipo = msg.get("tipo")
            if tipo == "_conexion":
                self.conectado = bool(msg.get("conectado"))
                if not self.conectado:
                    self._cambiar({"escena": "conectando", "texto": "Conectando con Felpudo..."})
                elif self.escena.get("escena") == "conectando":
                    self._cambiar({"escena": "espera", "texto": "¡Hola! Espera a tu profe"})
            elif tipo == "escena":
                self._cambiar(msg)

    def _cambiar(self, escena: Dict[str, Any]) -> None:
        self.escena = escena
        self.t0 = time.monotonic()
        nombre = escena.get("escena")
        if nombre == "celebracion":
            self._lanzar_confeti(140)
        elif nombre == "fin":
            self._lanzar_confeti(220)
        else:
            self._particulas.clear()

    # ------------------------------------------------------------------
    # Recursos gráficos con caché
    # ------------------------------------------------------------------
    def _fuente(self, tam: int) -> pygame.font.Font:
        if tam not in self._fuentes:
            ruta = None
            for nombre in ("dejavusans", "freesansbold", "liberationsans", "notosans"):
                ruta = pygame.font.match_font(nombre, bold=True)
                if ruta:
                    break
            self._fuentes[tam] = pygame.font.Font(ruta, tam)
        return self._fuentes[tam]

    def _texto(self, texto: str, tam: int, color: Color = TEXTO_OSCURO) -> pygame.Surface:
        clave = (texto, tam, color)
        if clave not in self._textos:
            if len(self._textos) > 300:
                self._textos.clear()
            self._textos[clave] = self._fuente(tam).render(texto, True, color)
        return self._textos[clave]

    def _lineas(self, texto: str, tam: int, ancho_max: int) -> List[str]:
        fuente = self._fuente(tam)
        lineas, actual = [], ""
        for palabra in texto.split():
            prueba = f"{actual} {palabra}".strip()
            if fuente.size(prueba)[0] <= ancho_max or not actual:
                actual = prueba
            else:
                lineas.append(actual)
                actual = palabra
        if actual:
            lineas.append(actual)
        return lineas

    def _texto_centrado(self, texto: str, tam: int, cy: int, ancho_max: int, color: Color = TEXTO_OSCURO,
                        cx: Optional[int] = None, sombra: bool = True) -> int:
        """Dibuja texto envuelto y centrado; reduce el tamaño si no cabe en 3 líneas. Devuelve el alto usado."""
        cx = self.W // 2 if cx is None else cx
        lineas = self._lineas(texto, tam, ancho_max)
        while len(lineas) > 3 and tam > 24:
            tam = int(tam * 0.85)
            lineas = self._lineas(texto, tam, ancho_max)
        alto_linea = int(tam * 1.2)
        y = cy - alto_linea * len(lineas) // 2
        for linea in lineas:
            if sombra:
                s = self._texto(linea, tam, (0, 0, 0))
                s.set_alpha(50)
                self.pantalla.blit(s, s.get_rect(center=(cx + 3, y + alto_linea // 2 + 4)))
                s.set_alpha(255)
            surf = self._texto(linea, tam, color)
            self.pantalla.blit(surf, surf.get_rect(center=(cx, y + alto_linea // 2)))
            y += alto_linea
        return alto_linea * len(lineas)

    def _fondo(self, nombre: str) -> pygame.Surface:
        clave = (nombre, (self.W, self.H))
        if clave not in self._fondos:
            arriba, abajo = FONDOS.get(nombre, FONDOS["espera"])
            surf = pygame.Surface((self.W, self.H))
            for y in range(self.H):
                k = y / max(1, self.H - 1)
                color = tuple(int(arriba[i] + (abajo[i] - arriba[i]) * k) for i in range(3))
                pygame.draw.line(surf, color, (0, y), (self.W, y))
            # Burbujas suaves decorativas (fijas)
            rnd = random.Random(hash(nombre) & 0xFFFF)
            capa = pygame.Surface((self.W, self.H), pygame.SRCALPHA)
            for _ in range(14):
                r = rnd.randint(self.H // 20, self.H // 7)
                pygame.draw.circle(capa, (255, 255, 255, 35), (rnd.randint(0, self.W), rnd.randint(0, self.H)), r)
            surf.blit(capa, (0, 0))
            self._fondos[clave] = surf.convert()
        return self._fondos[clave]

    def _imagen(self, ruta: Optional[str], ancho: int, alto: int) -> Optional[pygame.Surface]:
        if not ruta:
            return None
        clave = (ruta, ancho, alto)
        if clave not in self._imagenes:
            try:
                img = pygame.image.load(ruta).convert_alpha()
                escala = min(ancho / img.get_width(), alto / img.get_height())
                tam = (max(1, int(img.get_width() * escala)), max(1, int(img.get_height() * escala)))
                self._imagenes[clave] = pygame.transform.smoothscale(img, tam)
            except Exception as exc:
                print(f"[Pantalla] No se pudo cargar {ruta}: {exc}")
                self._imagenes[clave] = None
        return self._imagenes[clave]

    # ------------------------------------------------------------------
    # Elementos
    # ------------------------------------------------------------------
    def _oso(self, cx: int, cy: int, r: int, t: float, expresion: str = "normal") -> None:
        """Felpudo, la mascota, dibujado con formas simples."""
        s = self.pantalla
        if expresion == "feliz":
            cy -= int(abs(math.sin(t * 6)) * r * 0.35)  # salta
        else:
            cy += int(math.sin(t * 2) * r * 0.05)  # respira
        for dx in (-1, 1):
            pygame.draw.circle(s, MARRON, (cx + dx * int(r * 0.72), cy - int(r * 0.72)), int(r * 0.38))
            pygame.draw.circle(s, MARRON_CLARO, (cx + dx * int(r * 0.72), cy - int(r * 0.72)), int(r * 0.2))
        pygame.draw.circle(s, MARRON, (cx, cy), r)
        pygame.draw.ellipse(s, MARRON_CLARO, pygame.Rect(cx - int(r * 0.5), cy + int(r * 0.02), r, int(r * 0.72)))
        pygame.draw.ellipse(s, (60, 35, 25), pygame.Rect(cx - int(r * 0.16), cy + int(r * 0.08), int(r * 0.32), int(r * 0.2)))
        for dx in (-1, 1):
            pygame.draw.circle(s, (255, 150, 170), (cx + dx * int(r * 0.6), cy + int(r * 0.25)), int(r * 0.13))
        parpadeo = (t % 4.0) < 0.15
        for dx in (-1, 1):
            ex, ey = cx + dx * int(r * 0.35), cy - int(r * 0.2)
            if expresion == "feliz":
                pygame.draw.arc(s, (40, 25, 20), pygame.Rect(ex - int(r * 0.13), ey - int(r * 0.08), int(r * 0.26), int(r * 0.22)),
                                0.2, math.pi - 0.2, max(3, r // 18))
            elif parpadeo:
                pygame.draw.line(s, (40, 25, 20), (ex - int(r * 0.1), ey), (ex + int(r * 0.1), ey), max(3, r // 18))
            else:
                pygame.draw.circle(s, (40, 25, 20), (ex, ey), int(r * 0.1))
                pygame.draw.circle(s, BLANCO, (ex + int(r * 0.03), ey - int(r * 0.04)), max(2, int(r * 0.035)))
        boca = pygame.Rect(cx - int(r * 0.22), cy + int(r * 0.2), int(r * 0.44), int(r * 0.32))
        if expresion == "feliz":
            pygame.draw.ellipse(s, (150, 40, 50), boca)
        else:
            pygame.draw.arc(s, (60, 35, 25), boca, math.pi + 0.4, 2 * math.pi - 0.4, max(3, r // 18))

    def _progreso(self) -> None:
        prog = str(self.escena.get("progreso") or "")
        if "/" not in prog:
            return
        try:
            actual, total = (int(x) for x in prog.split("/", 1))
        except ValueError:
            return
        total = max(1, min(total, 20))
        r = max(8, self.H // 55)
        sep = r * 3
        x0 = self.W // 2 - (total - 1) * sep // 2
        y = int(self.H * 0.06)
        for i in range(total):
            hecho = i < actual - 1
            actual_i = i == actual - 1
            color = (72, 199, 116) if hecho else ((255, 160, 40) if actual_i else (255, 255, 255))
            radio = int(r * (1.35 if actual_i else 1.0))
            pygame.draw.circle(self.pantalla, color, (x0 + i * sep, y), radio)
            pygame.draw.circle(self.pantalla, TEXTO_OSCURO, (x0 + i * sep, y), radio, 2)

    def _barra_tiempo(self, t: float) -> None:
        limite = float(self.escena.get("tiempo_limite") or 0)
        if limite <= 0:
            return
        k = max(0.0, 1.0 - t / limite)
        alto = max(14, self.H // 40)
        margen = int(self.W * 0.1)
        fondo = pygame.Rect(margen, self.H - alto * 3, self.W - 2 * margen, alto)
        pygame.draw.rect(self.pantalla, (255, 255, 255), fondo, border_radius=alto // 2)
        color = (72, 199, 116) if k > 0.5 else ((255, 196, 0) if k > 0.25 else (255, 140, 60))
        lleno = fondo.copy()
        lleno.width = max(alto, int(fondo.width * k))
        pygame.draw.rect(self.pantalla, color, lleno, border_radius=alto // 2)

    def _espejo(self) -> None:
        if not (self.cfg.espejo and self.camara.activa):
            return
        frame = self.camara.frame_espejo()
        if frame is None:
            return
        h, w = frame.shape[:2]
        surf = pygame.image.frombuffer(frame.tobytes(), (w, h), "RGB")
        ancho = int(self.W * 0.24)
        alto = int(ancho * h / w)
        surf = pygame.transform.scale(surf, (ancho, alto))
        # Esquina superior derecha: no tapa el pictograma ni el texto de la instrucción
        x, y = self.W - ancho - int(self.W * 0.025), int(self.H * 0.04)
        marco = pygame.Rect(x - 6, y - 6, ancho + 12, alto + 12)
        pygame.draw.rect(self.pantalla, BLANCO, marco, border_radius=18)
        self.pantalla.blit(surf, (x, y))

    def _lanzar_confeti(self, n: int) -> None:
        self._particulas = [
            [random.uniform(0, self.W), random.uniform(-self.H, 0), random.uniform(-60, 60),
             random.uniform(120, 320), random.uniform(0, 360), random.uniform(-300, 300),
             random.choice(range(len(CONFETI)))]
            for _ in range(n)
        ]

    def _confeti(self, dt: float) -> None:
        tam = max(8, self.H // 60)
        for p in self._particulas:
            p[0] += p[2] * dt
            p[1] += p[3] * dt
            p[4] += p[5] * dt
            if p[1] > self.H + 20:
                p[1] = random.uniform(-80, -10)
            ancho = abs(math.cos(math.radians(p[4]))) * tam + 2
            pygame.draw.rect(self.pantalla, CONFETI[int(p[6])], pygame.Rect(p[0], p[1], ancho, tam * 0.6))

    def _estrella(self, cx: float, cy: float, r: float, ang: float, color: Color) -> None:
        puntos = []
        for i in range(10):
            radio = r if i % 2 == 0 else r * 0.45
            a = ang + i * math.pi / 5 - math.pi / 2
            puntos.append((cx + math.cos(a) * radio, cy + math.sin(a) * radio))
        pygame.draw.polygon(self.pantalla, color, puntos)
        pygame.draw.polygon(self.pantalla, (200, 140, 0), puntos, 3)

    # ------------------------------------------------------------------
    # Escenas
    # ------------------------------------------------------------------
    def _dibujar(self) -> None:
        nombre = str(self.escena.get("escena", "espera"))
        t = time.monotonic() - self.t0
        dt = 1.0 / max(1, self.cfg.fps_pantalla)
        self.pantalla.blit(self._fondo(nombre if nombre in FONDOS else "espera"), (0, 0))
        texto = str(self.escena.get("texto") or "")
        W, H = self.W, self.H
        tam_grande = int(H * 0.085)

        if nombre == "conectando":
            self._oso(W // 2, int(H * 0.4), int(H * 0.16), t)
            puntos = "." * (int(t * 2) % 4)
            self._texto_centrado(f"Conectando con Felpudo{puntos}", int(H * 0.06), int(H * 0.72), int(W * 0.8), BLANCO)

        elif nombre == "espera":
            self._oso(W // 2, int(H * 0.42), int(H * 0.2), t)
            self._texto_centrado(texto or "¡Hola! Espera a tu profe", tam_grande, int(H * 0.8), int(W * 0.85))

        elif nombre in ("instruccion", "pista"):
            self._progreso()
            img = self._imagen(self.escena.get("imagen_local"), int(W * 0.34), int(H * 0.46))
            if img:
                rect = img.get_rect(center=(W // 2, int(H * 0.38)))
                rebote = int(math.sin(t * 3) * H * 0.008)
                tarjeta = rect.inflate(int(H * 0.05), int(H * 0.05)).move(0, rebote)
                pygame.draw.rect(self.pantalla, BLANCO, tarjeta, border_radius=28)
                pygame.draw.rect(self.pantalla, (255, 170, 60) if nombre == "instruccion" else (100, 160, 255),
                                 tarjeta, 6, border_radius=28)
                self.pantalla.blit(img, rect.move(0, rebote))
                self._oso(int(W * 0.12), int(H * 0.55), int(H * 0.1), t)
                self._texto_centrado(texto, int(H * 0.07), int(H * 0.79), int(W * 0.7))
            else:
                self._oso(int(W * 0.5), int(H * 0.33), int(H * 0.15), t)
                self._texto_centrado(texto, tam_grande, int(H * 0.68), int(W * 0.62))
            self._barra_tiempo(t)
            self._espejo()

        elif nombre == "cuenta_regresiva":
            dur = float(self.escena.get("duracion") or 3)
            restante = max(1, math.ceil(dur - t))
            fase = (dur - t) % 1.0
            escala = 1.0 + 0.4 * fase
            numero = self._texto(str(restante), int(H * 0.38 * escala), BLANCO) if t < dur else self._texto("¡Ya!", int(H * 0.3), BLANCO)
            self.pantalla.blit(numero, numero.get_rect(center=(W // 2, int(H * 0.45))))
            self._texto_centrado(texto or "¡Prepárate!", int(H * 0.07), int(H * 0.85), int(W * 0.8), BLANCO)
            self._espejo()

        elif nombre == "celebracion":
            self._confeti(dt)
            self._oso(W // 2, int(H * 0.45), int(H * 0.2), t, "feliz")
            pulso = 1.0 + 0.06 * math.sin(t * 8)
            self._texto_centrado(texto or "¡Muy bien!", int(H * 0.12 * pulso), int(H * 0.14), int(W * 0.9), BLANCO)
            if self.escena.get("subtitulo"):
                self._texto_centrado(str(self.escena["subtitulo"]), int(H * 0.06), int(H * 0.84), int(W * 0.8))
            for i in range(5):
                a = t * 1.5 + i * 2 * math.pi / 5
                self._estrella(W // 2 + math.cos(a) * H * 0.33, H * 0.45 + math.sin(a) * H * 0.3, H * 0.04, t * 2, (255, 220, 60))

        elif nombre == "animo":
            img = self._imagen(self.escena.get("imagen_local"), int(W * 0.2), int(H * 0.28))
            self._oso(W // 2 if not img else int(W * 0.35), int(H * 0.38), int(H * 0.16), t)
            if img:
                rect = img.get_rect(center=(int(W * 0.66), int(H * 0.38)))
                pygame.draw.rect(self.pantalla, BLANCO, rect.inflate(30, 30), border_radius=24)
                self.pantalla.blit(img, rect)
            self._texto_centrado(texto or "¡Buen intento!", tam_grande, int(H * 0.76), int(W * 0.85))

        elif nombre == "fin":
            self._confeti(dt)
            self._oso(W // 2, int(H * 0.48), int(H * 0.17), t, "feliz")
            self._texto_centrado(texto or "¡Terminaste!", int(H * 0.075), int(H * 0.14), int(W * 0.9), BLANCO)
            total = int(self.escena.get("total") or 0)
            aciertos = int(self.escena.get("aciertos") or 0)
            if total > 0:
                n = min(total, 10)
                llenas = round(aciertos * n / total)
                r = H * 0.045
                sep = r * 2.6
                x0 = W / 2 - (n - 1) * sep / 2
                for i in range(n):
                    color = (255, 210, 50) if i < llenas else (235, 235, 245)
                    self._estrella(x0 + i * sep, H * 0.8, r * (1.0 + 0.08 * math.sin(t * 4 + i)), 0, color)

        else:
            self._oso(W // 2, int(H * 0.35), int(H * 0.15), t)
            self._texto_centrado(texto, tam_grande, int(H * 0.72), int(W * 0.85))
