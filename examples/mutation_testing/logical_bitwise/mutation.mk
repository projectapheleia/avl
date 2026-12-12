# Synthetic example for the "logical_bitwise" mutation class. 3 site(s), all
# of that one class, so the campaign shows the class on its own.
MUTATION_TYPES := logical_bitwise
MUTATION_COUNT := 3

# The RTL tests vectors for being non-zero with && and !, which every simulator
# accepts and which is where this slip does its damage. Verilator alone reports
# a logical operator on a vector as a width warning, and stops on warnings, so
# that one warning is turned off here - for the golden design and the mutants
# alike. Nothing else is waived.
COMPILE_ARGS += -Wno-WIDTHTRUNC
