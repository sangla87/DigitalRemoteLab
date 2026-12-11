-- Transmisor UART 8N1. Un pulso de `start` con `data` válido inicia el envío; `busy` está a '1'
-- hasta terminar (los `start` recibidos mientras tanto se ignoran).

library ieee;
use ieee.std_logic_1164.all;

entity uart_tx is
  generic (CLKS_PER_BIT : positive := 868);
  port (
    clk   : in  std_logic;
    start : in  std_logic;
    data  : in  std_logic_vector(7 downto 0);
    tx    : out std_logic;
    busy  : out std_logic
  );
end entity uart_tx;

architecture rtl of uart_tx is
  type state_t is (S_IDLE, S_START, S_DATA, S_STOP);
  signal state   : state_t := S_IDLE;
  signal cnt     : integer range 0 to CLKS_PER_BIT - 1 := 0;
  signal bit_idx : integer range 0 to 7 := 0;
  signal shreg   : std_logic_vector(7 downto 0) := (others => '0');
begin
  busy <= '0' when state = S_IDLE else '1';

  process (clk)
  begin
    if rising_edge(clk) then
      case state is
        when S_IDLE =>
          tx      <= '1';
          cnt     <= 0;
          bit_idx <= 0;
          if start = '1' then
            shreg <= data;
            state <= S_START;
          end if;
        when S_START =>
          tx <= '0';
          if cnt = CLKS_PER_BIT - 1 then
            cnt   <= 0;
            state <= S_DATA;
          else
            cnt <= cnt + 1;
          end if;
        when S_DATA =>
          tx <= shreg(0);
          if cnt = CLKS_PER_BIT - 1 then
            cnt   <= 0;
            shreg <= '1' & shreg(7 downto 1);
            if bit_idx = 7 then
              state <= S_STOP;
            else
              bit_idx <= bit_idx + 1;
            end if;
          else
            cnt <= cnt + 1;
          end if;
        when S_STOP =>
          tx <= '1';
          if cnt = CLKS_PER_BIT - 1 then
            cnt   <= 0;
            state <= S_IDLE;
          else
            cnt <= cnt + 1;
          end if;
      end case;
    end if;
  end process;
end architecture rtl;
