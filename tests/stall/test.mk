UPROGS += user/_stall
fs.img: user/_stall
user/_stall: private LDFLAGS += --strip-debug
