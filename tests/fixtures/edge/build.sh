g++ -O2 -ffp-contract=off a.cpp
g++ -O2 a.cpp # no -ffast-math here
# -ffast-math is mentioned only in a comment
g++ -fno-fast-math a.cpp
g++ -funsafe-math-optimizations a.cpp
