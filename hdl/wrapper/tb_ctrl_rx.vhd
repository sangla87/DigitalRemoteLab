-- Banco de pruebas de ctrl_rx (CLKS_PER_BIT = 8, TIMEOUT_CLKS = 400):
--  1. arranca todo a cero;
--  2. trama correcta: interruptores, botones, modo y pulso;
--  3. suma incorrecta y sincronismo incorrecto: se ignoran;
--  4. bytes basura antes del sincronismo: la trama siguiente se aplica;
--  5. trama truncada: tras el tiempo de espera se recupera con la trama siguiente;
--  6. una trama nueva sustituye a la anterior (estado completo, también bajar el pulso).

library ieee;
use ieee.std_logic_1164.all;

entity tb_ctrl_rx is
end entity tb_ctrl_rx;

architecture sim of tb_ctrl_rx is
  constant T   : time := 10 ns;
  constant CPB : positive := 8;
  signal clk     : std_logic := '0';
  signal running : boolean := true;
  signal line_rx : std_logic := '1';
  signal sw      : std_logic_vector(15 downto 0);
  signal btn     : std_logic_vector(4 downto 0);
  signal mode    : std_logic_vector(1 downto 0);
  signal pulse   : std_logic;
begin
  clk <= not clk after T / 2 when running else clk;

  dut : entity work.ctrl_rx
    generic map (CLKS_PER_BIT => CPB, TIMEOUT_CLKS => 400)
    port map (clk => clk, rx => line_rx, sw => sw, btn => btn, mode => mode, pulse => pulse);

  process
    procedure send_byte (b : in std_logic_vector(7 downto 0)) is
    begin
      line_rx <= '0';
      wait for CPB * T;
      for i in 0 to 7 loop
        line_rx <= b(i);
        wait for CPB * T;
      end loop;
      line_rx <= '1';
      wait for CPB * T;
    end procedure;

    procedure send_frame (
      sync : in std_logic_vector(7 downto 0);
      hi, lo, ctl : in std_logic_vector(7 downto 0);
      sum : in std_logic_vector(7 downto 0)) is
    begin
      send_byte(sync);
      send_byte(hi);
      send_byte(lo);
      send_byte(ctl);
      send_byte(sum);
      wait for 4 * CPB * T;
    end procedure;

    procedure good_frame (hi, lo, ctl : in std_logic_vector(7 downto 0)) is
    begin
      send_frame(x"A5", hi, lo, ctl, hi xor lo xor ctl);
    end procedure;
  begin
    wait for 20 * T;
    assert sw = x"0000" and btn = "00000" and mode = "00" and pulse = '0'
      report "los registros no arrancan a cero" severity failure;

    -- 2. trama correcta: SW = 0x81C3, BTN = 10101, modo 11 (manual), pulso = 1
    good_frame(x"81", x"C3", x"F5");
    assert sw = x"81C3" report "SW incorrectos" severity failure;
    assert btn = "10101" report "BTN incorrectos" severity failure;
    assert mode = "11" and pulse = '1' report "modo o pulso incorrectos" severity failure;

    -- 3. suma incorrecta y sincronismo incorrecto: sin cambios
    send_frame(x"A5", x"00", x"00", x"00", x"01");
    assert sw = x"81C3" and mode = "11" report "se aplicó una trama con suma incorrecta" severity failure;
    send_frame(x"5A", x"00", x"00", x"00", x"00");
    assert sw = x"81C3" and mode = "11" report "se aplicó una trama sin sincronismo" severity failure;

    -- 4. basura antes del sincronismo (incluye bytes sueltos distintos de 0xA5)
    send_byte(x"00");
    send_byte(x"FF");
    send_byte(x"12");
    good_frame(x"0F", x"F0", x"21");  -- btn = 00001, modo 01, pulso 0
    assert sw = x"0FF0" and btn = "00001" and mode = "01" and pulse = '0'
      report "no se recuperó tras la basura" severity failure;

    -- 5. trama truncada (sincronismo + 2 bytes) y espera mayor que TIMEOUT_CLKS
    send_byte(x"A5");
    send_byte(x"AA");
    send_byte(x"BB");
    wait for 600 * T;
    good_frame(x"00", x"01", x"40");  -- btn = 00000, modo 10, pulso 0
    assert sw = x"0001" and btn = "00000" and mode = "10"
      report "no se recuperó tras la trama truncada" severity failure;

    -- 6. el estado completo sustituye al anterior
    good_frame(x"FF", x"FF", x"9F");  -- btn = 11111, modo 00, pulso 1
    assert sw = x"FFFF" and btn = "11111" and mode = "00" and pulse = '1'
      report "el estado no se sustituyó" severity failure;
    good_frame(x"FF", x"FF", x"1F");  -- pulso 0
    assert pulse = '0' report "el pulso no bajó" severity failure;

    report "banco de pruebas superado";
    running <= false;
    wait;
  end process;
end architecture sim;
