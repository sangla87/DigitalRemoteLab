-- Banco de pruebas de uart_tx y uart_rx con CLKS_PER_BIT = 8:
--  1. bucle tx -> rx con varios bytes (incluidos 0x00, 0xFF, 0x55 y 0xA5);
--  2. un receptor alimentado a mano: byte correcto, error de trama (parada a '0') y pulso espurio.

library ieee;
use ieee.std_logic_1164.all;

entity tb_uart is
end entity tb_uart;

architecture sim of tb_uart is
  constant T   : time := 10 ns;
  constant CPB : positive := 8;
  signal clk     : std_logic := '0';
  signal running : boolean := true;

  signal tx_start, tx_busy, line_tx : std_logic := '0';
  signal tx_data : std_logic_vector(7 downto 0) := (others => '0');
  signal loop_data : std_logic_vector(7 downto 0);
  signal loop_valid : std_logic;
  signal loop_count : natural := 0;
  signal loop_last : std_logic_vector(7 downto 0) := (others => '0');

  signal raw : std_logic := '1';
  signal raw_data : std_logic_vector(7 downto 0);
  signal raw_valid : std_logic;
  signal raw_count : natural := 0;
  signal raw_last : std_logic_vector(7 downto 0) := (others => '0');
begin
  clk <= not clk after T / 2 when running else clk;

  tx_i : entity work.uart_tx
    generic map (CLKS_PER_BIT => CPB)
    port map (clk => clk, start => tx_start, data => tx_data, tx => line_tx, busy => tx_busy);

  loop_rx : entity work.uart_rx
    generic map (CLKS_PER_BIT => CPB)
    port map (clk => clk, rx => line_tx, data => loop_data, valid => loop_valid);

  raw_rx : entity work.uart_rx
    generic map (CLKS_PER_BIT => CPB)
    port map (clk => clk, rx => raw, data => raw_data, valid => raw_valid);

  process (clk)
  begin
    if rising_edge(clk) then
      if loop_valid = '1' then
        loop_count <= loop_count + 1;
        loop_last  <= loop_data;
      end if;
      if raw_valid = '1' then
        raw_count <= raw_count + 1;
        raw_last  <= raw_data;
      end if;
    end if;
  end process;

  stim : process
    procedure send(b : std_logic_vector(7 downto 0)) is
    begin
      wait until rising_edge(clk) and tx_busy = '0';
      tx_data  <= b;
      tx_start <= '1';
      wait until rising_edge(clk);
      tx_start <= '0';
    end procedure;

    -- Una trama escrita a mano en `raw`, con el bit de parada indicado.
    procedure frame(b : std_logic_vector(7 downto 0); stop : std_logic) is
    begin
      raw <= '0';
      wait for CPB * T;
      for i in 0 to 7 loop
        raw <= b(i);
        wait for CPB * T;
      end loop;
      raw <= stop;
      wait for CPB * T;
      raw <= '1';
      wait for 2 * CPB * T;
    end procedure;

    type byte_array is array (natural range <>) of std_logic_vector(7 downto 0);
    constant BYTES : byte_array := (x"55", x"A5", x"00", x"FF", x"01", x"80");
  begin
    wait for 4 * T;

    for i in BYTES'range loop
      send(BYTES(i));
      wait until loop_count = i + 1 for 20 * CPB * T;
      assert loop_count = i + 1 report "bucle: no llegó el byte " & integer'image(i) severity failure;
      assert loop_last = BYTES(i) report "bucle: byte " & integer'image(i) & " distinto" severity failure;
    end loop;
    assert loop_count = BYTES'length report "bucle: bytes de más" severity failure;

    frame(x"3C", '1');
    assert raw_count = 1 and raw_last = x"3C" report "trama correcta no recibida" severity failure;

    frame(x"C3", '0');                            -- error de trama: se descarta
    assert raw_count = 1 report "una trama con parada a '0' no debía aceptarse" severity failure;

    raw <= '0';                                   -- pulso espurio de medio bit
    wait for CPB * T / 4;
    raw <= '1';
    wait for 4 * CPB * T;
    assert raw_count = 1 report "un pulso espurio no debía producir un byte" severity failure;

    frame(x"7E", '1');                            -- sigue funcionando tras los errores
    assert raw_count = 2 and raw_last = x"7E" report "no se recuperó tras los errores" severity failure;

    report "banco de pruebas superado";
    running <= false;
    wait;
  end process;
end architecture sim;
