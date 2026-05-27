def fibonacci(n):
    """生成斐波那契数列的前 n 项"""
    fib_list = []
    a, b = 0, 1
    for _ in range(n):
        fib_list.append(a)
        a, b = b, a + b
    return fib_list


if __name__ == "__main__":
    n = 10
    result = fibonacci(n)
    print(f"斐波那契数列前 {n} 项：")
    print(result)
