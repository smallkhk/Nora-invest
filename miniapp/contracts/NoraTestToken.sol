// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {ERC20} from "@openzeppelin/contracts/token/ERC20/ERC20.sol";

/// @notice Fixed-supply ERC-20 for the mainnet launch smoke test.
contract NoraTestToken is ERC20 {
    constructor(string memory name_, string memory symbol_, address recipient) ERC20(name_, symbol_) {
        _mint(recipient, 100_000 * 10 ** decimals());
    }
}

/// @notice Creates fixed-supply tokens and mints the supply to the caller.
contract NoraTestTokenFactory {
    event TokenCreated(address indexed creator, address indexed token);

    function createToken(string calldata name, string calldata symbol) external returns (address token) {
        require(bytes(name).length > 0 && bytes(name).length <= 192, "Invalid name");
        require(bytes(symbol).length >= 2 && bytes(symbol).length <= 10, "Invalid symbol");
        token = address(new NoraTestToken(name, symbol, msg.sender));
        emit TokenCreated(msg.sender, token);
    }
}
