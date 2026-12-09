-- Diseño de reposo: se carga al terminar cada turno para que la placa no conserve el circuito del
-- alumno anterior. No enciende nada. Lo compila `drl build-idle`.
library ieee;
use ieee.std_logic_1164.all;

entity main is
  port (
    LED0: out std_logic );
end main;

architecture Behavioral of main is
begin
  LED0 <= '0';
end Behavioral;
