# Genera el .bit del diseño de prueba de la UART (eco) con Vivado en modo batch.
#
# Uso (desde la raíz del repositorio):
#   vivado -mode batch -nojournal -nolog -source scripts/build_uart_test.tcl -tclargs nexys4
#   (o nexys4ddr). Resultado: build/<placa>/uart_test.bit

if {$argc < 1} {
    puts "ERROR: indica la placa: nexys4 o nexys4ddr"
    exit 1
}
set board [lindex $argv 0]
set root  [file normalize [file join [file dirname [info script]] ..]]
set xdc   [file join $root hdl uart_test $board.xdc]
if {![file exists $xdc]} {
    puts "ERROR: no existe $xdc (placas disponibles: nexys4, nexys4ddr)"
    exit 1
}
set out [file join $root build $board uart_test.bit]
file mkdir [file dirname $out]

set part xc7a100tcsg324-1
read_vhdl [file join $root hdl uart uart_rx.vhd]
read_vhdl [file join $root hdl uart uart_tx.vhd]
read_vhdl [file join $root hdl uart_test uart_test.vhd]
read_xdc  $xdc

synth_design -top uart_test -part $part
opt_design
place_design
route_design
report_timing_summary -max_paths 1
write_bitstream -force $out
puts "OK: bitstream generado en $out"
