// replaybench host shim — register access is a no-op on the PC.
#pragma once
#define WRITE_PERI_REG(addr, val) ((void)(addr), (void)(val))
#define READ_PERI_REG(addr) (0u)
