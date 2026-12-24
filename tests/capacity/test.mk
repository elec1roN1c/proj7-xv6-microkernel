UPROGS += user/_capacity
fs.img: user/_capacity
user/_capacity: private LDFLAGS += --strip-debug
