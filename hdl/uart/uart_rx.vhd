-- Receptor UART 8N1. Muestrea en mitad de cada bit. Si el bit de parada no es '1' (error de
-- trama), el byte se descarta. `valid` es un pulso de un ciclo de reloj con `data` ya estable.
-- Por defecto: 115200 baudios con un reloj de 100 MHz (100e6 / 115200 = 868).

library ieee;
use ieee.std_logic_1164.all;

entity uart_rx is
  generic (CLKS_PER_BIT : positive := 868);
  port (
    clk   : in  std_logic;
    rx    : in  std_logic;                       -- asíncrono: se sincroniza aquí
    data  : out std_logic_vector(7 downto 0);
    valid : out std_logic
  );
end entity uart_rx;

architecture rtl of uart_rx is
  type state_t is (S_IDLE, S_START, S_DATA, S_STOP);
  signal state   : state_t := S_IDLE;
  signal sync    : std_logic_vector(1 downto 0) := "11";
  signal cnt     : integer range 0 to CLKS_PER_BIT - 1 := 0;
  signal bit_idx : integer range 0 to 7 := 0;
  signal shreg   : std_logic_vector(7 downto 0) := (others => '0');
begin
  process (clk)
  begin
    if rising_edge(clk) then
      sync  <= sync(0) & rx;
      valid <= '0';
      case state is
        when S_IDLE =>
          cnt     <= 0;
          bit_idx <= 0;
          if sync(1) = '0' then
            state <= S_START;
          end if;
        when S_START =>                          -- comprueba el bit de inicio a mitad de bit
          if cnt = (CLKS_PER_BIT - 1) / 2 then
            cnt <= 0;
            if sync(1) = '0' then
              state <= S_DATA;
            else
              state <= S_IDLE;                   -- pulso espurio
            end if;
          else
            cnt <= cnt + 1;
          end if;
        when S_DATA =>                           -- un periodo completo hasta la mitad del bit siguiente
          if cnt = CLKS_PER_BIT - 1 then
            cnt   <= 0;
            shreg <= sync(1) & shreg(7 downto 1);   -- primero el bit menos significativo
            if bit_idx = 7 then
              state <= S_STOP;
            else
              bit_idx <= bit_idx + 1;
            end if;
          else
            cnt <= cnt + 1;
          end if;
        when S_STOP =>
          if cnt = CLKS_PER_BIT - 1 then
            cnt   <= 0;
            state <= S_IDLE;
            if sync(1) = '1' then
              data  <= shreg;
              valid <= '1';
            end if;
          else
            cnt <= cnt + 1;
          end if;
      end case;
    end if;
  end process;
end architecture rtl;
