#!/usr/bin/env python3
# Copyright 2024 Apheleia
#
# Description:
# Apheleia Verification Library - locate the SystemVerilog shipped with AVL

from importlib.resources import files


def main():
    """
    ``avl-get-verilog``: print the path of ``avl_uvm.sv``, the SystemVerilog
    AVL ships for a testbench that also holds UVM components, for use in a
    Makefile.
    """
    print(files("avl.rtl").joinpath("avl_uvm.sv"))


if __name__ == "__main__":
    main()
