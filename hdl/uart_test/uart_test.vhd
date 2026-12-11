-- Diseño de prueba de la UART por el USB de programación (etapa 3).
--
--   Todo byte recibido (115200 baudios, 8N1) se devuelve por la UART (eco) y se muestra:
--     LED[7:0]   último byte recibido
--     LED[15:8]  contador de bytes recibidos (módulo 256)
--
-- Nombres de los pines según Digilent: UART_TXD_IN es la línea que el PC TRANSMITE (entrada de la
-- FPGA, pin C4) y UART_RXD_OUT es la que el PC RECIBE (salida de la FPGA, pin D4).

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity uart_test is
  generic (CLKS_PER_BIT : positive := 868);
  port (
    CLK100MHZ    : in  std_logic;
    UART_TXD_IN  : in  std_logic;
    UART_RXD_OUT : out std_logic;
    LED          : out std_logic_vector(15 downto 0)
  );
end entity uart_test;

architecture rtl of uart_test is
  signal rx_data  : std_logic_vector(7 downto 0);
  signal rx_valid : std_logic;
  signal last     : std_logic_vector(7 downto 0) := (others => '0');
  signal count    : unsigned(7 downto 0) := (others => '0');
  signal tx_busy  : std_logic;
begin
  rx_i : entity work.uart_rx
    generic map (CLKS_PER_BIT => CLKS_PER_BIT)
    port map (clk => CLK100MHZ, rx => UART_TXD_IN, data => rx_data, valid => rx_valid);

  tx_i : entity work.uart_tx
    generic map (CLKS_PER_BIT => CLKS_PER_BIT)
    port map (clk => CLK100MHZ, start => rx_valid, data => rx_data, tx => UART_RXD_OUT, busy => tx_busy);

  process (CLK100MHZ)
  begin
    if rising_edge(CLK100MHZ) then
      if rx_valid = '1' then
        last  <= rx_data;
        count <= count + 1;
      end if;
    end if;
  end process;

  LED(7 downto 0)  <= last;
  LED(15 downto 8) <= std_logic_vector(count);
end architecture rtl;
