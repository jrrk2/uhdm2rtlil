// verilator_cells.v -- the cells of a `verilator --struct-only-output` netlist,
// for Yosys (read by test/verilator_frontend.sh).
//
// The emitter (openXC7/verilator, branch `synthesis`, src/V3EmitStruct.cpp)
// says its cells are "defined in structural_primitives.sv", but the published
// copy of that file predates it: no IS_ASYNC / INIT_VAL on dff_en (every reset
// there is asynchronous), no dffn_en, no *_signed comparators, no modulo, no
// memory_*_sync.  These definitions follow what the emitter writes and what
// its own consumer (src/struct_netlist.h, src/V3EmitMap.cpp) takes it to mean.
//
// Every module is named vl_<cell>: verilator_struct.py renames the instances,
// so a design with a module of its own called `adder` or `mux2` is not
// mistaken for the cell.

// ---- registers --------------------------------------------------------------
// The reset wins over the enable.  INIT_VAL is present only for a register
// with a non-zero declaration value; without it there is no init.
module vl_dff_en #(
  parameter WIDTH = 1, parameter RESET_VAL = 0, parameter IS_ASYNC = 0,
  parameter INIT_VAL = {WIDTH{1'bx}}
) (
  input clk, input rst, input en, input [WIDTH-1:0] d, output reg [WIDTH-1:0] q
);
  initial q = INIT_VAL;
  generate if (IS_ASYNC) begin : g_async
    always @(posedge clk or posedge rst)
      if (rst) q <= RESET_VAL; else if (en) q <= d;
  end else begin : g_sync
    always @(posedge clk)
      if (rst) q <= RESET_VAL; else if (en) q <= d;
  end endgenerate
endmodule

module vl_dffn_en #(
  parameter WIDTH = 1, parameter RESET_VAL = 0, parameter IS_ASYNC = 0,
  parameter INIT_VAL = {WIDTH{1'bx}}
) (
  input clk, input rst, input en, input [WIDTH-1:0] d, output reg [WIDTH-1:0] q
);
  initial q = INIT_VAL;
  generate if (IS_ASYNC) begin : g_async
    always @(negedge clk or posedge rst)
      if (rst) q <= RESET_VAL; else if (en) q <= d;
  end else begin : g_sync
    always @(negedge clk)
      if (rst) q <= RESET_VAL; else if (en) q <= d;
  end endgenerate
endmodule

module vl_latch_en #(parameter WIDTH = 1) (
  input en, input [WIDTH-1:0] d, output reg [WIDTH-1:0] q
);
  always @* if (en) q = d;
endmodule

// ---- arithmetic -------------------------------------------------------------
module vl_adder #(parameter WIDTH = 1) (
  input [WIDTH-1:0] a, input [WIDTH-1:0] b, output [WIDTH-1:0] out);
  assign out = a + b;
endmodule
module vl_adder_carry #(parameter WIDTH = 1) (
  input [WIDTH-1:0] a, input [WIDTH-1:0] b, input cin,
  output [WIDTH-1:0] out, output cout);
  assign {cout, out} = a + b + cin;
endmodule
module vl_subtractor #(parameter WIDTH = 1) (
  input [WIDTH-1:0] a, input [WIDTH-1:0] b, output [WIDTH-1:0] out);
  assign out = a - b;
endmodule
module vl_negator #(parameter WIDTH = 1) (
  input [WIDTH-1:0] in, output [WIDTH-1:0] out);
  assign out = -in;
endmodule
module vl_multiplier #(parameter WIDTH = 1) (
  input [WIDTH-1:0] a, input [WIDTH-1:0] b, output [WIDTH-1:0] out);
  assign out = a * b;
endmodule
module vl_multiplier_signed #(parameter WIDTH = 1) (
  input signed [WIDTH-1:0] a, input signed [WIDTH-1:0] b, output signed [WIDTH-1:0] out);
  assign out = a * b;
endmodule
module vl_divider #(parameter WIDTH = 1) (
  input [WIDTH-1:0] a, input [WIDTH-1:0] b, output [WIDTH-1:0] out);
  assign out = a / b;
endmodule
module vl_divider_signed #(parameter WIDTH = 1) (
  input signed [WIDTH-1:0] a, input signed [WIDTH-1:0] b, output signed [WIDTH-1:0] out);
  assign out = a / b;
endmodule
module vl_modulo #(parameter WIDTH = 1) (
  input [WIDTH-1:0] a, input [WIDTH-1:0] b, output [WIDTH-1:0] out);
  assign out = a % b;
endmodule
module vl_modulo_signed #(parameter WIDTH = 1) (
  input signed [WIDTH-1:0] a, input signed [WIDTH-1:0] b, output signed [WIDTH-1:0] out);
  assign out = a % b;
endmodule

// ---- logic ------------------------------------------------------------------
module vl_bitwise_and #(parameter WIDTH = 1) (
  input [WIDTH-1:0] a, input [WIDTH-1:0] b, output [WIDTH-1:0] out);
  assign out = a & b;
endmodule
module vl_bitwise_or #(parameter WIDTH = 1) (
  input [WIDTH-1:0] a, input [WIDTH-1:0] b, output [WIDTH-1:0] out);
  assign out = a | b;
endmodule
module vl_bitwise_xor #(parameter WIDTH = 1) (
  input [WIDTH-1:0] a, input [WIDTH-1:0] b, output [WIDTH-1:0] out);
  assign out = a ^ b;
endmodule
module vl_bitwise_not #(parameter WIDTH = 1) (
  input [WIDTH-1:0] in, output [WIDTH-1:0] out);
  assign out = ~in;
endmodule
module vl_reduction_and #(parameter WIDTH = 1) (input [WIDTH-1:0] in, output out);
  assign out = &in;
endmodule
module vl_reduction_or #(parameter WIDTH = 1) (input [WIDTH-1:0] in, output out);
  assign out = |in;
endmodule
module vl_reduction_xor #(parameter WIDTH = 1) (input [WIDTH-1:0] in, output out);
  assign out = ^in;
endmodule
module vl_logical_not (input in, output out);
  assign out = !in;
endmodule
module vl_mux2 #(parameter WIDTH = 1) (
  input sel, input [WIDTH-1:0] in0, input [WIDTH-1:0] in1, output [WIDTH-1:0] out);
  assign out = sel ? in1 : in0;
endmodule

// ---- comparison -------------------------------------------------------------
module vl_comparator_eq #(parameter WIDTH = 1) (
  input [WIDTH-1:0] a, input [WIDTH-1:0] b, output out);
  assign out = a == b;
endmodule
module vl_comparator_neq #(parameter WIDTH = 1) (
  input [WIDTH-1:0] a, input [WIDTH-1:0] b, output out);
  assign out = a != b;
endmodule
module vl_comparator_lt #(parameter WIDTH = 1) (
  input [WIDTH-1:0] a, input [WIDTH-1:0] b, output out);
  assign out = a < b;
endmodule
module vl_comparator_lte #(parameter WIDTH = 1) (
  input [WIDTH-1:0] a, input [WIDTH-1:0] b, output out);
  assign out = a <= b;
endmodule
module vl_comparator_gt #(parameter WIDTH = 1) (
  input [WIDTH-1:0] a, input [WIDTH-1:0] b, output out);
  assign out = a > b;
endmodule
module vl_comparator_gte #(parameter WIDTH = 1) (
  input [WIDTH-1:0] a, input [WIDTH-1:0] b, output out);
  assign out = a >= b;
endmodule
module vl_comparator_lt_signed #(parameter WIDTH = 1) (
  input signed [WIDTH-1:0] a, input signed [WIDTH-1:0] b, output out);
  assign out = a < b;
endmodule
module vl_comparator_lte_signed #(parameter WIDTH = 1) (
  input signed [WIDTH-1:0] a, input signed [WIDTH-1:0] b, output out);
  assign out = a <= b;
endmodule
module vl_comparator_gt_signed #(parameter WIDTH = 1) (
  input signed [WIDTH-1:0] a, input signed [WIDTH-1:0] b, output out);
  assign out = a > b;
endmodule
module vl_comparator_gte_signed #(parameter WIDTH = 1) (
  input signed [WIDTH-1:0] a, input signed [WIDTH-1:0] b, output out);
  assign out = a >= b;
endmodule

// ---- shifts -----------------------------------------------------------------
// WIDTH is the width of `a` and `out`; the amount comes at its own width, often
// 32 bits.  A WIDTH-wide `b` would cut its upper bits off and turn a shift by
// 16 of a 4-bit value into a shift by 0, so `b` is wide and zero-extended.
module vl_shifter_left #(parameter WIDTH = 1) (
  input [WIDTH-1:0] a, input [127:0] b, output [WIDTH-1:0] out);
  assign out = a << b;
endmodule
module vl_shifter_right #(parameter WIDTH = 1) (
  input [WIDTH-1:0] a, input [127:0] b, output [WIDTH-1:0] out);
  assign out = a >> b;
endmodule
module vl_shifter_right_arith #(parameter WIDTH = 1) (
  input signed [WIDTH-1:0] a, input [127:0] b, output signed [WIDTH-1:0] out);
  assign out = a >>> b;
endmodule

// ---- memories ---------------------------------------------------------------
// DEPTH is given when fewer words than the address reaches are declared.
// Asynchronous-read memories:
module vl_memory_sp #(
  parameter ADDR_WIDTH = 1, parameter DATA_WIDTH = 1,
  parameter DEPTH = 1 << ADDR_WIDTH, parameter INIT_FILE = ""
) (
  input clk, input we, input [ADDR_WIDTH-1:0] addr,
  input [DATA_WIDTH-1:0] wdata, output [DATA_WIDTH-1:0] rdata
);
  reg [DATA_WIDTH-1:0] mem [0:DEPTH-1];
  generate if (INIT_FILE != "") begin : g_init
    initial $readmemh(INIT_FILE, mem);
  end endgenerate
  always @(posedge clk) if (we) mem[addr] <= wdata;
  assign rdata = mem[addr];
endmodule

module vl_memory_1w2r #(
  parameter ADDR_WIDTH = 1, parameter DATA_WIDTH = 1,
  parameter DEPTH = 1 << ADDR_WIDTH, parameter INIT_FILE = ""
) (
  input clk, input we, input [ADDR_WIDTH-1:0] waddr, input [DATA_WIDTH-1:0] wdata,
  input [ADDR_WIDTH-1:0] raddr1, input [ADDR_WIDTH-1:0] raddr2,
  output [DATA_WIDTH-1:0] rdata1, output [DATA_WIDTH-1:0] rdata2
);
  reg [DATA_WIDTH-1:0] mem [0:DEPTH-1];
  generate if (INIT_FILE != "") begin : g_init
    initial $readmemh(INIT_FILE, mem);
  end endgenerate
  always @(posedge clk) if (we) mem[waddr] <= wdata;
  assign rdata1 = mem[raddr1];
  assign rdata2 = mem[raddr2];
endmodule

// Port 2 wins a write to the same word.
module vl_memory_2w2r_rf #(
  parameter ADDR_WIDTH = 1, parameter DATA_WIDTH = 1,
  parameter DEPTH = 1 << ADDR_WIDTH, parameter INIT_FILE = ""
) (
  input clk,
  input we1, input [ADDR_WIDTH-1:0] waddr1, input [DATA_WIDTH-1:0] wdata1,
  input we2, input [ADDR_WIDTH-1:0] waddr2, input [DATA_WIDTH-1:0] wdata2,
  input [ADDR_WIDTH-1:0] raddr1, input [ADDR_WIDTH-1:0] raddr2,
  output [DATA_WIDTH-1:0] rdata1, output [DATA_WIDTH-1:0] rdata2
);
  reg [DATA_WIDTH-1:0] mem [0:DEPTH-1];
  generate if (INIT_FILE != "") begin : g_init
    initial $readmemh(INIT_FILE, mem);
  end endgenerate
  always @(posedge clk) begin
    if (we1) mem[waddr1] <= wdata1;
    if (we2) mem[waddr2] <= wdata2;
  end
  assign rdata1 = mem[raddr1];
  assign rdata2 = mem[raddr2];
endmodule

// Synchronous-read memories: a read of the word being written gets the old
// one.  HELD<n> / READ_FIRST<n> describe what a block RAM's output does in a
// cycle that writes without reading; the emitter adds the hold logic around
// the cell itself, so the value there is never used.
module vl_memory_1w1r_sync #(
  parameter ADDR_WIDTH = 1, parameter DATA_WIDTH = 1,
  parameter DEPTH = 1 << ADDR_WIDTH, parameter INIT_FILE = ""
) (
  input clk, input we, input [ADDR_WIDTH-1:0] waddr, input [DATA_WIDTH-1:0] wdata,
  input re, input [ADDR_WIDTH-1:0] raddr, output reg [DATA_WIDTH-1:0] rdata
);
  reg [DATA_WIDTH-1:0] mem [0:DEPTH-1];
  generate if (INIT_FILE != "") begin : g_init
    initial $readmemh(INIT_FILE, mem);
  end endgenerate
  always @(posedge clk) begin
    if (we) mem[waddr] <= wdata;
    if (re) rdata <= mem[raddr];
  end
endmodule

module vl_memory_1w2r_sync #(
  parameter ADDR_WIDTH = 1, parameter DATA_WIDTH = 1,
  parameter DEPTH = 1 << ADDR_WIDTH, parameter INIT_FILE = "",
  parameter HELD1 = 0, parameter HELD2 = 0
) (
  input clk, input we, input [ADDR_WIDTH-1:0] waddr, input [DATA_WIDTH-1:0] wdata,
  input re1, input [ADDR_WIDTH-1:0] raddr1, output reg [DATA_WIDTH-1:0] rdata1,
  input re2, input [ADDR_WIDTH-1:0] raddr2, output reg [DATA_WIDTH-1:0] rdata2
);
  reg [DATA_WIDTH-1:0] mem [0:DEPTH-1];
  generate if (INIT_FILE != "") begin : g_init
    initial $readmemh(INIT_FILE, mem);
  end endgenerate
  always @(posedge clk) begin
    if (we) mem[waddr] <= wdata;
    if (re1) rdata1 <= mem[raddr1];
    if (re2) rdata2 <= mem[raddr2];
  end
endmodule

// en<n> is (write or read) on port n.
module vl_memory_tdp_sync #(
  parameter ADDR_WIDTH = 1, parameter DATA_WIDTH = 1,
  parameter DEPTH = 1 << ADDR_WIDTH, parameter INIT_FILE = "",
  parameter READ_FIRST1 = 0, parameter READ_FIRST2 = 0
) (
  input clk1, input en1, input we1, input [ADDR_WIDTH-1:0] addr1,
  input [DATA_WIDTH-1:0] wdata1, output reg [DATA_WIDTH-1:0] rdata1,
  input clk2, input en2, input we2, input [ADDR_WIDTH-1:0] addr2,
  input [DATA_WIDTH-1:0] wdata2, output reg [DATA_WIDTH-1:0] rdata2
);
  reg [DATA_WIDTH-1:0] mem [0:DEPTH-1];
  generate if (INIT_FILE != "") begin : g_init
    initial $readmemh(INIT_FILE, mem);
  end endgenerate
  always @(posedge clk1) if (en1) begin
    if (we1) mem[addr1] <= wdata1;
    if (READ_FIRST1 || !we1) rdata1 <= mem[addr1];
  end
  always @(posedge clk2) if (en2) begin
    if (we2) mem[addr2] <= wdata2;
    if (READ_FIRST2 || !we2) rdata2 <= mem[addr2];
  end
endmodule
