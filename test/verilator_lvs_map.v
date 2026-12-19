// The cells lvs_equiv reads, for verilator_equiv.py: what abc -lut 6 and
// dfflegalize leave, as the Xilinx primitives of the same function.
module \$lut (A, Y);
  parameter WIDTH = 0;
  parameter LUT = 0;
  input [WIDTH-1:0] A;
  output Y;
  generate
    if (WIDTH == 1) LUT1 #(.INIT(LUT[1:0])) _TECHMAP_REPLACE_ (.O(Y), .I0(A[0]));
    else if (WIDTH == 2) LUT2 #(.INIT(LUT[3:0])) _TECHMAP_REPLACE_ (.O(Y), .I0(A[0]), .I1(A[1]));
    else if (WIDTH == 3) LUT3 #(.INIT(LUT[7:0])) _TECHMAP_REPLACE_ (.O(Y), .I0(A[0]), .I1(A[1]), .I2(A[2]));
    else if (WIDTH == 4) LUT4 #(.INIT(LUT[15:0])) _TECHMAP_REPLACE_ (.O(Y), .I0(A[0]), .I1(A[1]), .I2(A[2]), .I3(A[3]));
    else if (WIDTH == 5) LUT5 #(.INIT(LUT[31:0])) _TECHMAP_REPLACE_ (.O(Y), .I0(A[0]), .I1(A[1]), .I2(A[2]), .I3(A[3]), .I4(A[4]));
    else if (WIDTH == 6) LUT6 #(.INIT(LUT[63:0])) _TECHMAP_REPLACE_ (.O(Y), .I0(A[0]), .I1(A[1]), .I2(A[2]), .I3(A[3]), .I4(A[4]), .I5(A[5]));
    else wire _TECHMAP_FAIL_ = 1;
  endgenerate
endmodule
module \$_DFF_P_ (input D, C, output Q);
  parameter _TECHMAP_WIREINIT_Q_ = 1'b0;
  FDRE #(.INIT(_TECHMAP_WIREINIT_Q_)) _TECHMAP_REPLACE_ (.D(D), .C(C), .Q(Q), .CE(1'b1), .R(1'b0));
endmodule
module \$_DFF_PP0_ (input D, C, R, output Q);
  parameter _TECHMAP_WIREINIT_Q_ = 1'b0;
  FDCE #(.INIT(_TECHMAP_WIREINIT_Q_)) _TECHMAP_REPLACE_ (.D(D), .C(C), .Q(Q), .CE(1'b1), .CLR(R));
endmodule
module \$_DFF_PP1_ (input D, C, R, output Q);
  parameter _TECHMAP_WIREINIT_Q_ = 1'b0;
  FDPE #(.INIT(_TECHMAP_WIREINIT_Q_)) _TECHMAP_REPLACE_ (.D(D), .C(C), .Q(Q), .CE(1'b1), .PRE(R));
endmodule
