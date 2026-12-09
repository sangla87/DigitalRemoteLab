-- Receptor de los controles virtuales: convierte las tramas de la UART en los registros que
-- alimentan al diseño del alumno (interruptores, botones, modo de reloj y pulso del reloj manual).
--
-- Trama de 5 bytes (ver docs/etapa-3-diseno.md):
--   0xA5 | SW[15:8] | SW[7:0] | btn(4..0), modo(6..5), pulso(7) | XOR de los bytes 1 a 3
--
-- Solo se aplica una trama con sincronismo y suma correctos; si no, se ignora y los registros
-- conservan su valor. Si entre dos bytes de una trama pasan TIMEOUT_CLKS ciclos sin recibir nada,
-- se descarta lo recibido y se vuelve a esperar el sincronismo (así un byte perdido no desalinea
-- las tramas siguientes). Todos los registros arrancan a cero tras cargar el .bit.

library ieee;
use ieee.std_logic_1164.all;

entity ctrl_rx is
  generic (
    CLKS_PER_BIT : positive := 868;       -- 115200 baudios con un reloj de 100 MHz
    TIMEOUT_CLKS : positive := 100_000    -- 1 ms entre bytes de una misma trama
  );
  port (
    clk   : in  std_logic;
    rx    : in  std_logic;                -- UART_TXD_IN de la placa (asíncrono)
    sw    : out std_logic_vector(15 downto 0);
    btn   : out std_logic_vector(4 downto 0);
    mode  : out std_logic_vector(1 downto 0);
    pulse : out std_logic
  );
end entity ctrl_rx;

architecture rtl of ctrl_rx is
  type state_t is (W_SYNC, W_HI, W_LO, W_CTL, W_SUM);
  signal state : state_t := W_SYNC;
  signal data  : std_logic_vector(7 downto 0);
  signal valid : std_logic;
  signal b_hi, b_lo, b_ctl : std_logic_vector(7 downto 0) := (others => '0');
  signal idle  : integer range 0 to TIMEOUT_CLKS := 0;

  signal sw_r    : std_logic_vector(15 downto 0) := (others => '0');
  signal btn_r   : std_logic_vector(4 downto 0)  := (others => '0');
  signal mode_r  : std_logic_vector(1 downto 0)  := (others => '0');
  signal pulse_r : std_logic := '0';
begin
  rx_i : entity work.uart_rx
    generic map (CLKS_PER_BIT => CLKS_PER_BIT)
    port map (clk => clk, rx => rx, data => data, valid => valid);

  process (clk)
  begin
    if rising_edge(clk) then
      if valid = '1' then
        idle <= 0;
        case state is
          when W_SYNC =>
            if data = x"A5" then
              state <= W_HI;
            end if;
          when W_HI =>
            b_hi  <= data;
            state <= W_LO;
          when W_LO =>
            b_lo  <= data;
            state <= W_CTL;
          when W_CTL =>
            b_ctl <= data;
            state <= W_SUM;
          when W_SUM =>
            if data = (b_hi xor b_lo xor b_ctl) then
              sw_r    <= b_hi & b_lo;
              btn_r   <= b_ctl(4 downto 0);
              mode_r  <= b_ctl(6 downto 5);
              pulse_r <= b_ctl(7);
            end if;
            state <= W_SYNC;
        end case;
      elsif state = W_SYNC then
        idle <= 0;
      elsif idle = TIMEOUT_CLKS - 1 then
        idle  <= 0;
        state <= W_SYNC;
      else
        idle <= idle + 1;
      end if;
    end if;
  end process;

  sw    <= sw_r;
  btn   <= btn_r;
  mode  <= mode_r;
  pulse <= pulse_r;
end architecture rtl;
