"""Genera `drl_top.vhd` y el XDC para un diseño de alumno ya validado con `portcheck`.

`drl_top` es la entidad superior real: recibe el reloj de 100 MHz de la placa y la UART del USB,
entrega al diseño del alumno (`main`) uno de los relojes lentos de `clock_gen` y conecta sus
salidas a los pines. Sus interruptores y botones **no** son los de la placa: salen de `ctrl_rx`,
que decodifica las tramas que envía el servidor por la UART (etapa 3, `docs/etapa-3-diseno.md`);
lo mismo ocurre con el modo de reloj (1 kHz, 1 Hz, 10 Hz o manual) y con el pulso del reloj
manual. Las salidas que el alumno no usa quedan apagadas y los segmentos y ánodos (activos a nivel
bajo en la placa) se invierten, de modo que en Digital `1` significa «encendido».
"""

from __future__ import annotations

from dataclasses import dataclass

from digitalremotelab.errors import DRLError
from digitalremotelab.pins import CLOCK_PIN, CLOCK_PORT, UART_PIN, UART_PORT, pins_for
from digitalremotelab.portcheck import VhdlInfo

CLOCK_MODES = {"1khz": "00", "1hz": "01", "10hz": "10", "manual": "11"}
DEFAULT_CLOCK_MODE = "1hz"  # modo inicial: el servidor lo envía por la UART tras cargar el diseño

LEDS = tuple(f"LED{i}" for i in range(16))
DISPLAY = (*(f"SEG_{c}" for c in "ABCDEFG"), "SEG_DP", *(f"AN{i}" for i in range(8)))


class WrapperError(DRLError):
    """No se puede generar el envoltorio para esa combinación de diseño, placa y reloj."""


@dataclass(frozen=True)
class Wrapper:
    vhdl: str
    xdc: str
    clock_mode: str  # modo de reloj inicial; cambia en ejecución desde la web


def generate_wrapper(info: VhdlInfo, model: str, clock_mode: str = DEFAULT_CLOCK_MODE) -> Wrapper:
    if clock_mode not in CLOCK_MODES:
        raise WrapperError(
            f"Modo de reloj desconocido: «{clock_mode}». Disponibles: {', '.join(CLOCK_MODES)}."
        )
    try:
        pins = pins_for(model)
    except KeyError as exc:
        raise WrapperError(str(exc.args[0])) from None

    uses_clk = "CLK" in info.inputs
    data_inputs = [n for n in info.inputs if n != "CLK"]
    used_outputs = set(info.outputs)

    lines: list[str] = []
    add = lines.append
    add("-- Generado por DigitalRemoteLab: no editar a mano.")
    add("library ieee;")
    add("use ieee.std_logic_1164.all;")
    add("")
    add("entity drl_top is")
    add("  generic (USE_BUFG : boolean := true);")
    add("  port (")
    ports = [f"    {CLOCK_PORT} : in  std_logic", f"    {UART_PORT} : in  std_logic"]
    ports += [f"    {n} : out std_logic" for n in (*LEDS, *DISPLAY)]
    add(";\n".join(ports))
    add("  );")
    add("end entity drl_top;")
    add("")
    add("architecture rtl of drl_top is")
    add("  signal student_clk : std_logic := '0';")
    add("  signal ctrl_sw : std_logic_vector(15 downto 0);")
    add("  signal ctrl_btn : std_logic_vector(4 downto 0);")
    add("  signal ctrl_mode : std_logic_vector(1 downto 0);")
    add("  signal ctrl_pulse : std_logic;")
    for n in info.outputs:
        add(f"  signal s_{n} : std_logic;")
    add("begin")
    add("")
    add("  -- Controles virtuales: tramas de la UART -> interruptores, botones, modo y pulso.")
    add("  ctrl_i : entity work.ctrl_rx")
    add(
        f"    port map (clk => {CLOCK_PORT}, rx => {UART_PORT}, sw => ctrl_sw, btn => ctrl_btn,"
        " mode => ctrl_mode, pulse => ctrl_pulse);"
    )
    add("")
    if uses_clk:
        add("  clock_i : entity work.clock_gen")
        add("    generic map (USE_BUFG => USE_BUFG)")
        add(
            f"    port map (clk => {CLOCK_PORT}, mode => ctrl_mode, "
            "pulse => ctrl_pulse, clk_out => student_clk);"
        )
        add("")
    add("  student : entity work.main")
    maps = []
    if uses_clk:
        maps.append("CLK => student_clk")
    for n in data_inputs:
        index = n[2:] if n.startswith("SW") else n[3:]
        maps.append(f"{n} => ctrl_{'sw' if n.startswith('SW') else 'btn'}({index})")
    maps += [f"{n} => s_{n}" for n in info.outputs]
    add("    port map (" + ",\n              ".join(maps) + ");")
    add("")
    for n in LEDS:
        add(f"  {n} <= s_{n};" if n in used_outputs else f"  {n} <= '0';")
    add("  -- Segmentos y ánodos: activos a nivel bajo en la placa.")
    for n in DISPLAY:
        add(f"  {n} <= not s_{n};" if n in used_outputs else f"  {n} <= '1';")
    add("")
    add("end architecture rtl;")
    vhdl = "\n".join(lines) + "\n"

    xdc: list[str] = [
        f"# Generado por DigitalRemoteLab para {model}: no editar a mano.",
        f"set_property -dict {{ PACKAGE_PIN {CLOCK_PIN} IOSTANDARD LVCMOS33 }} "
        f"[get_ports {{ {CLOCK_PORT} }}]",
        f"create_clock -add -name sys_clk_pin -period 10.00 -waveform {{0 5}} "
        f"[get_ports {{ {CLOCK_PORT} }}]",
    ]
    xdc.append(
        f"set_property -dict {{ PACKAGE_PIN {UART_PIN} IOSTANDARD LVCMOS33 }} "
        f"[get_ports {{ {UART_PORT} }}]"
    )
    for n in (*LEDS, *DISPLAY):
        p = pins[n]
        xdc.append(
            f"set_property -dict {{ PACKAGE_PIN {p.pin} IOSTANDARD {p.iostandard} }} "
            f"[get_ports {{ {n} }}]"
        )
    return Wrapper(vhdl=vhdl, xdc="\n".join(xdc) + "\n", clock_mode=clock_mode)
